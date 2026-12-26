"""Detachable panels and saved layouts (decision B8).

Every panel is a :class:`QDockWidget`: it can be undocked into its own window (also onto a
second screen), docked back by double-clicking its title, closed and reopened from the View
menu. The arrangement is saved when the program closes and restored at the next start.
Named layouts ("Measuring", "Evaluating" ...) can be saved, loaded and deleted.
"""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path

from PySide6.QtCore import QByteArray, Qt
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QDockWidget, QMainWindow, QMenu, QWidget

__all__ = ["DockManager"]

log = logging.getLogger(__name__)

_AREAS = {
    "left": Qt.DockWidgetArea.LeftDockWidgetArea,
    "right": Qt.DockWidgetArea.RightDockWidgetArea,
    "bottom": Qt.DockWidgetArea.BottomDockWidgetArea,
    "top": Qt.DockWidgetArea.TopDockWidgetArea,
}


class DockManager:
    """Creates the dock panels of a main window and saves/restores their arrangement.

    Args:
        window: The main window.
        layout_file: JSON file for the last arrangement and the named layouts.
    """

    LAST = "__last__"

    def __init__(self, window: QMainWindow, layout_file: Path) -> None:
        """Create the manager."""
        self.window = window
        self.layout_file = layout_file
        self.docks: dict[str, QDockWidget] = {}
        self._default_state: QByteArray | None = None
        self._default_floating: set[str] = set()
        window.setDockOptions(
            QMainWindow.DockOption.AllowNestedDocks
            | QMainWindow.DockOption.AllowTabbedDocks
            | QMainWindow.DockOption.AnimatedDocks
        )

    def add(
        self, key: str, title: str, widget: QWidget, area: str = "right", visible: bool = True
    ) -> QDockWidget:
        """Add a panel.

        Args:
            key: Stable id (used to save the layout).
            title: Title shown on the panel.
            widget: Content.
            area: ``left``, ``right``, ``bottom`` or ``top``.
            visible: Shown at the first start.
        """
        dock = QDockWidget(title, self.window)
        dock.setObjectName(f"dock_{key}")
        dock.setWidget(widget)
        dock.setFeatures(
            QDockWidget.DockWidgetFeature.DockWidgetClosable
            | QDockWidget.DockWidgetFeature.DockWidgetMovable
            | QDockWidget.DockWidgetFeature.DockWidgetFloatable
        )
        tip = "Drag the title to move the panel; double-click it to undock or dock back."
        dock.setToolTip(tip)
        self.window.addDockWidget(_AREAS[area], dock)
        dock.setVisible(visible)
        self.docks[key] = dock
        return dock

    def show(self, key: str) -> None:
        """Show and raise a panel (re-docks it if it was closed)."""
        dock = self.docks[key]
        dock.setVisible(True)
        dock.raise_()

    def fill_menu(self, menu: QMenu) -> None:
        """Add a checkable entry per panel to ``menu``."""
        for dock in self.docks.values():
            action: QAction = dock.toggleViewAction()
            menu.addAction(action)

    def shown(self) -> set[str]:
        """Panels that are switched on (also those behind another tab), without own windows."""
        return {k for k, d in self.docks.items() if not d.isHidden() and not d.isFloating()}

    def show_only(self, keys: set[str]) -> None:
        """Show exactly these panels in the window; undocked ones stay as they are."""
        for key, dock in self.docks.items():
            if not dock.isFloating() and dock.isHidden() == (key in keys):
                dock.setVisible(key in keys)

    # ------------------------------------------------------------------ persistence
    def remember_default(self) -> None:
        """Store the arrangement right after creating the panels (for "Reset layout")."""
        self._default_state = self.window.saveState()
        self._default_floating = {k for k, d in self.docks.items() if d.isFloating()}

    def reset(self) -> None:
        """Back to the arrangement of the first start."""
        if self._default_state is not None:
            self.window.restoreState(self._default_state)
            for key, dock in self.docks.items():
                if dock.isFloating() and key not in self._default_floating:
                    dock.setFloating(False)

    def _read(self) -> dict[str, dict[str, str]]:
        try:
            data = json.loads(self.layout_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write(self, data: dict[str, dict[str, str]]) -> None:
        self.layout_file.parent.mkdir(parents=True, exist_ok=True)
        self.layout_file.write_text(json.dumps(data, indent=1), encoding="utf-8")

    def _capture(self) -> dict[str, str]:
        state = bytes(self.window.saveState().data())
        geometry = bytes(self.window.saveGeometry().data())
        return {
            "state": base64.b64encode(state).decode("ascii"),
            "geometry": base64.b64encode(geometry).decode("ascii"),
        }

    def _apply(self, entry: dict[str, str], geometry: bool) -> bool:
        try:
            state = QByteArray(base64.b64decode(entry["state"]))
            if geometry and entry.get("geometry"):
                self.window.restoreGeometry(QByteArray(base64.b64decode(entry["geometry"])))
            return bool(self.window.restoreState(state))
        except (KeyError, ValueError) as exc:
            log.warning("Layout cannot be restored: %s", exc)
            return False

    def save_last(self) -> None:
        """Save the current arrangement (called when the window closes)."""
        data = self._read()
        data[self.LAST] = self._capture()
        self._write(data)

    def restore_last(self, geometry: bool = True) -> bool:
        """Restore the arrangement of the last session (``geometry``: and the window size)."""
        entry = self._read().get(self.LAST)
        return self._apply(entry, geometry=geometry) if entry else False

    def layout_names(self) -> list[str]:
        """Names of the saved layouts."""
        return sorted(k for k in self._read() if k != self.LAST)

    def save_layout(self, name: str) -> None:
        """Save the current arrangement under a name."""
        if not name or name == self.LAST:
            raise ValueError("invalid layout name")
        data = self._read()
        data[name] = self._capture()
        self._write(data)

    def load_layout(self, name: str) -> bool:
        """Apply a saved layout."""
        entry = self._read().get(name)
        return self._apply(entry, geometry=False) if entry else False

    def delete_layout(self, name: str) -> None:
        """Delete a saved layout."""
        data = self._read()
        if data.pop(name, None) is not None:
            self._write(data)
