"""Settings dialog built from :data:`frsuite.core.settings.DEFINITIONS` (decision B1).

Pages: "Settings" (frequently used), "Advanced settings" (rarely changed) and "Hints" (all
hints disabled with "Don't show again", decision B2). Each settings page has "Reset to
defaults". Values are only applied with OK/Apply.
"""

from __future__ import annotations

import functools
import math
from typing import Any

from PySide6.QtCore import QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractButton,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from frsuite.core.settings import DEFINITIONS, SettingDef, Settings
from frsuite.core.units import UnitError, convert, parse_number

__all__ = ["SettingsDialog"]


class _PathEdit(QWidget):
    def __init__(self, value: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.edit = QLineEdit(value)
        btn = QPushButton("...")
        btn.setFixedWidth(32)
        btn.clicked.connect(self._browse)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.edit, 1)
        lay.addWidget(btn)

    def _browse(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose a folder", self.edit.text())
        if folder:
            self.edit.setText(folder)


def _editor(d: SettingDef, value: Any) -> QWidget:
    w: QWidget
    if d.kind == "bool":
        cb = QCheckBox()
        cb.setChecked(bool(value))
        w = cb
    elif d.kind == "int":
        sb = QSpinBox()
        sb.setRange(
            int(d.minimum if d.minimum is not None else -(10**9)),
            int(d.maximum if d.maximum is not None else 10**9),
        )
        sb.setValue(int(value))
        if d.unit:
            sb.setSuffix(f" {d.unit}")
        w = sb
    elif d.kind == "float":
        ds = QDoubleSpinBox()
        ds.setDecimals(4)
        ds.setRange(
            d.minimum if d.minimum is not None else -1e12,
            d.maximum if d.maximum is not None else 1e12,
        )
        ds.setValue(float(value))
        if d.unit:
            ds.setSuffix(f" {d.unit}")
        w = ds
    elif d.kind == "optional":
        edit = QLineEdit("" if value is None else f"{float(value):.12g}")
        edit.setPlaceholderText("not used")
        w = edit
    elif d.kind == "choice":
        combo = QComboBox()
        for val, label in d.choices:
            combo.addItem(label, val)
        combo.setCurrentIndex(
            max(
                0,
                [c for c, _ in d.choices].index(value) if value in [c for c, _ in d.choices] else 0,
            )
        )
        w = combo
    elif d.kind == "path":
        w = _PathEdit(str(value))
    else:
        w = QLineEdit(str(value))
    w.setToolTip(d.help)
    w.setObjectName(d.key)
    return w


def _read(d: SettingDef, w: QWidget) -> Any:
    if isinstance(w, QCheckBox):
        return w.isChecked()
    if isinstance(w, QSpinBox):
        return w.value()
    if isinstance(w, QDoubleSpinBox):
        return w.value()
    if isinstance(w, QComboBox):
        return w.currentData()
    if isinstance(w, _PathEdit):
        return w.edit.text()
    if isinstance(w, QLineEdit):
        if d.kind == "optional":
            return _optional(d, w.text())
        return w.text()
    raise TypeError(d.key)


def _optional(d: SettingDef, text: str) -> float | None:
    """Number of an optional field, ``None`` if it is empty."""
    if not text.strip():
        return None
    parsed = parse_number(text)
    value = parsed.value
    if value is None or not math.isfinite(value) or value <= 0:
        raise ValueError(f"{d.label}: '{text}' is not a positive number (empty = not used)")
    if parsed.unit:
        try:
            value = convert(value, parsed.unit, d.unit)
        except UnitError as exc:
            raise ValueError(f"{d.label}: please enter the value in {d.unit}") from exc
    return float(value)


class SettingsDialog(QDialog):
    """Dialog for all settings. Changes are written to ``settings`` on OK/Apply.

    Signals:
        applied: The settings were written.
    """

    applied = Signal()

    def __init__(self, settings: Settings, parent: QWidget | None = None, page: int = 0) -> None:
        """Create the dialog.

        Args:
            settings: Settings to edit.
            parent: Parent widget.
            page: Page shown first (0 settings, 1 advanced, 2 hints).
        """
        super().__init__(parent)
        self.setWindowTitle("Settings")
        self.resize(640, 560)
        self.settings = settings
        self.editors: dict[str, QWidget] = {}
        self.tabs = QTabWidget()
        self.tabs.addTab(self._page("basic"), "Settings")
        self.tabs.addTab(self._page("advanced"), "Advanced settings")
        self.tabs.addTab(self._hints_page(), "Hints")
        self.tabs.setCurrentIndex(page)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok
            | QDialogButtonBox.StandardButton.Cancel
            | QDialogButtonBox.StandardButton.Apply
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        buttons.clicked.connect(self._clicked)
        self._buttons = buttons
        lay = QVBoxLayout(self)
        lay.addWidget(self.tabs)
        lay.addWidget(buttons)

    # ------------------------------------------------------------------ pages
    def _page(self, level: str) -> QWidget:
        inner = QWidget()
        lay = QVBoxLayout(inner)
        groups: dict[str, QFormLayout] = {}
        for d in DEFINITIONS:
            if d.level != level:
                continue
            if d.group not in groups:
                box = QGroupBox(d.group)
                groups[d.group] = QFormLayout(box)
                lay.addWidget(box)
            w = _editor(d, self.settings.get(d.key))
            self.editors[d.key] = w
            unit = f" [{d.unit}]" if d.kind == "optional" and d.unit else ""
            label = QLabel(d.label + unit)
            label.setToolTip(d.help)
            groups[d.group].addRow(label, w)
        lay.addStretch(1)
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(lambda: self._reset(level))
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(reset)
        lay.addLayout(row)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(inner)
        return scroll

    def _hints_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.addWidget(QLabel("Hints you switched off with “Don't show again”:"))
        self.hint_list = QListWidget()
        lay.addWidget(self.hint_list, 1)
        row = QHBoxLayout()
        one = QPushButton("Show selected again")
        every = QPushButton("Show all again")
        one.clicked.connect(self._hint_again)
        every.clicked.connect(self._hints_all_again)
        row.addStretch(1)
        row.addWidget(one)
        row.addWidget(every)
        lay.addLayout(row)
        self._fill_hints()
        return page

    def _fill_hints(self) -> None:
        self.hint_list.clear()
        for hid, title in sorted(self.settings.hidden_hints.items(), key=lambda kv: kv[1]):
            item = QListWidgetItem(title)
            item.setData(256, hid)
            self.hint_list.addItem(item)
        if not self.settings.hidden_hints:
            self.hint_list.addItem("(none)")

    def _hint_again(self) -> None:
        for item in self.hint_list.selectedItems():
            hid = item.data(256)
            if hid:
                self.settings.show_hint_again(str(hid))
        self.settings.save()
        self._fill_hints()

    def _hints_all_again(self) -> None:
        self.settings.show_hint_again(None)
        self.settings.save()
        self._fill_hints()

    # ------------------------------------------------------------------ actions
    def _reset(self, level: str) -> None:
        for d in DEFINITIONS:
            if d.level != level:
                continue
            old = self.editors[d.key]
            new = _editor(d, d.default)
            holder = old.parentWidget()
            form = holder.layout() if holder is not None else None
            if isinstance(form, QFormLayout):
                form.replaceWidget(old, new)
                old.deleteLater()
                self.editors[d.key] = new

    def _clicked(self, button: QAbstractButton) -> None:
        if self._buttons.buttonRole(button) == QDialogButtonBox.ButtonRole.ApplyRole:
            self.apply()

    def apply(self) -> bool:
        """Validate and store the edited values; returns False if a value was refused."""
        errors = []
        for d in DEFINITIONS:
            try:
                value = _read(d, self.editors[d.key])
            except ValueError as exc:
                errors.append(str(exc))
                continue
            if d.kind == "bool" and d.warn_when_off and self.settings.get(d.key) and not value:
                answer = QMessageBox.warning(
                    self,
                    d.label,
                    f"{d.warn_when_off}\n\nSwitch it off anyway?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if answer != QMessageBox.StandardButton.Yes:
                    w = self.editors[d.key]
                    if isinstance(w, QCheckBox):
                        w.setChecked(True)
                    continue
            try:
                self.settings.set(d.key, value)
            except ValueError as exc:
                errors.append(str(exc))
        if errors:
            QMessageBox.warning(self, "Settings", "\n".join(errors))
            return False
        self.settings.save()
        self.applied.emit()
        return True

    def show_setting(self, key: str) -> None:
        """Scroll to a setting and put the cursor there."""
        w = self.editors[key]
        for i in range(self.tabs.count()):
            area = self.tabs.widget(i)
            if isinstance(area, QScrollArea) and area.isAncestorOf(w):
                self.tabs.setCurrentIndex(i)
                # after the layout of the opened dialog is done
                QTimer.singleShot(0, area, functools.partial(area.ensureWidgetVisible, w, 0, 200))
        w.setFocus()

    def accept(self) -> None:
        """Apply and close."""
        if self.apply():
            super().accept()
