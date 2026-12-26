"""Analysis views made of tiles: plots in four places, as tabs or own windows.

:class:`PanelPage` is the base of the views *FreqScan* and *ParamScan*. It
keeps the arrangement of the tiles, offers a *Tiles* menu to switch them on and off and
remembers which measurement is shown. :class:`IdleWork` fills overview maps in small steps, so
that opening many files does not block the window.
"""

from __future__ import annotations

import functools
import logging
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, Qt, QTimer
from PySide6.QtGui import QAction, QShowEvent
from PySide6.QtWidgets import (
    QMenu,
    QPushButton,
    QToolButton,
    QWidget,
)

from frsuite.apps.analyze.base import AnalysisContext, AnalysisPage, selected_files
from frsuite.apps.analyze.player import SweepPlayer
from frsuite.gui_common.tile_area import TileArea
from frsuite.gui_common.tooltips import set_tip
from frsuite.io import MeasurementFile

__all__ = ["IdleWork", "PanelPage"]

log = logging.getLogger(__name__)


class IdleWork(QObject):
    """Runs a function for many items while the window stays usable (one item per event)."""

    def __init__(
        self, work: Callable[[Any], object], done: Callable[[], None], parent: QObject | None = None
    ) -> None:
        """Create the worker; ``work(item)`` per item, ``done()`` in between and at the end."""
        super().__init__(parent)
        self.work = work
        self.done = done
        self.items: list[Any] = []
        self._count = 0
        self._timer = QTimer(self)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._step)

    def start(self, items: Sequence[Any]) -> None:
        """Replace the open items and start."""
        self.items = list(items)
        self._count = 0
        if self.items:
            self._timer.start()
        else:
            self._timer.stop()

    def _one(self) -> None:
        item = self.items.pop(0)
        try:
            self.work(item)
        except (OSError, ValueError) as exc:  # one damaged file must not stop the others
            log.warning("Overview map: %s", exc)

    def _step(self) -> None:
        if self.items:
            self._one()
            self._count += 1
        if not self.items:
            self._timer.stop()
            self.done()
        elif self._count % 10 == 0:
            self.done()

    def finish(self) -> None:
        """Do all open items now."""
        if not self.items:
            return
        self._timer.stop()
        while self.items:
            self._one()
        self.done()


class PanelPage(AnalysisPage):
    """View whose plots are movable tiles and which shows one measurement at a time."""

    def __init__(self, ctx: AnalysisContext, parent: QWidget | None = None) -> None:
        """Create the page (the subclass then calls :meth:`build_panels`)."""
        super().__init__(ctx, parent)
        self.toggles: dict[str, QAction] = {}
        self._selected_before: tuple[int, ...] | None = None
        self._sweep_before: tuple[int, int] | None = None
        self.current: int | None = None
        self.pinned = False
        self._settled = False

    # ------------------------------------------------------------------ tiles
    def build_panels(
        self,
        layout_file: Path,
        panels: Sequence[tuple[str, str, QWidget]],
        places: Sequence[Sequence[str]],
        columns: float = 0.5,
        rows: tuple[float, float] = (0.5, 0.5),
        off: Sequence[str] = (),
    ) -> None:
        """Create the tiles ``(key, title, widget)`` and the *Tiles* menu.

        ``places``, ``columns``, ``rows`` and ``off`` are the first arrangement, see
        :meth:`TileArea.arrange`; the last one is brought back from ``layout_file``.
        """
        self.panels = TileArea(layout_file)
        self.tiles_btn = QToolButton()
        self.tiles_btn.setText("Tiles")
        self.tiles_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.tiles_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        set_tip(self.tiles_btn, "panels.menu")
        self.tiles_menu = QMenu(self.tiles_btn)
        self.tiles_btn.setMenu(self.tiles_menu)
        self.reset_btn = QPushButton("Reset layout")
        set_tip(self.reset_btn, "panels.reset")
        self.reset_btn.clicked.connect(self.reset_layout)
        for key, title, widget in panels:
            self.panels.add(key, title, widget)
        self.panels.arrange(places, columns, rows, off)
        self.panels.restore_last()
        for key, title, _widget in panels:
            action = QAction(title, self)
            action.setCheckable(True)
            action.setChecked(self.panels.is_on(key))
            action.toggled.connect(functools.partial(self.panels.set_shown, key))
            self.toggles[key] = action
            self.tiles_menu.addAction(action)
        self.panels.switched.connect(lambda key, on: self.toggles[key].setChecked(on))

    def showEvent(self, event: QShowEvent) -> None:  # noqa: N802 - Qt API
        """Open the own windows when the view is shown first."""
        super().showEvent(event)
        if not self._settled:
            self._settled = True
            QTimer.singleShot(0, self.panels.open_windows)

    def link_x(self, plots: Sequence[Any]) -> None:
        """Same x range in all plots.

        ``setXLink`` compares the positions on the screen and cuts plots that lie beside or
        below each other with another width, so the ranges are copied here.
        """
        busy = False

        def copy(source: Any, rng: Any) -> None:
            nonlocal busy
            if busy:
                return
            busy = True
            try:
                for p in plots:
                    if p is not source:
                        p.setXRange(*rng, padding=0)
            finally:
                busy = False

        for p in plots:
            p.sigXRangeChanged.connect(lambda _vb, rng, src=p: copy(src, rng))

    def shows(self, key: str) -> bool:
        """True if a tile is switched on."""
        return self.toggles[key].isChecked()

    def reset_layout(self) -> None:
        """All tiles back to their first place."""
        self.panels.reset()

    # ------------------------------------------------------------------ sweeps
    def scan_sweeps(self) -> tuple[MeasurementFile | None, list[int]]:
        """Measurement shown and its sweeps in the order of the x axis."""
        return None, []

    def add_player(self) -> SweepPlayer:
        """Create the play bar; it shows the sweeps of :meth:`scan_sweeps` one after the other."""
        self.player = SweepPlayer()
        self.player.moved.connect(self._played)
        return self.player

    def _played(self, position: int) -> None:
        _mf, order = self.scan_sweeps()
        if 0 <= position < len(order):
            self.pinned = True  # the mouse must not take over
            self.select_sweep(order[position])

    def select_sweep(self, k: int) -> None:
        """Show sweep ``k`` in all tiles."""
        raise NotImplementedError

    def sync_player(self, new: bool = False) -> None:
        """Slider to the sweep shown (``new``: another measurement or order)."""
        _mf, order = self.scan_sweeps()
        k = order.index(self.current) if self.current in order else 0
        if new:
            self.player.set_steps(len(order), k)
        else:
            self.player.set_position(k)

    def add_compare_menu(self, plots: Sequence[tuple[Any, str, str]]) -> None:
        """Entries in the right-click menu of plots: ``(plot, kind of curve, text)``."""
        for plot, kind, text in plots:
            menu = plot.getPlotItem().vb.menu
            first = menu.actions()[0] if menu.actions() else None
            every = QAction(f"Compare all sweeps: {text}", menu)
            every.triggered.connect(lambda _on=False, k=kind: self.compare_all(k))
            one = QAction("Add this sweep to Compare", menu)
            one.triggered.connect(lambda _on=False: self.compare_current())
            for action in (every, one):
                menu.insertAction(first, action)
            menu.insertSeparator(first)

    def compare_all(self, kind: str) -> None:
        """Open *Compare sweeps* with all sweeps of the measurement."""
        mf, order = self.scan_sweeps()
        if mf is not None:
            self.ctx.compare([(mf, i) for i in order], kind)

    def compare_current(self) -> None:
        """Add the sweep shown to *Compare sweeps*."""
        mf, _order = self.scan_sweeps()
        if mf is not None and self.current is not None:
            self.ctx.compare([(mf, self.current)])

    def selected_sweep(self, mf: MeasurementFile | None) -> int | None:
        """The sweep if just one sweep of ``mf`` was newly selected in the *Data* panel."""
        sel = self.ctx.selection()
        one = sel[0] if len(sel) == 1 and sel[0][0].n_sweeps > 1 else None
        key = None if one is None else (id(one[0]), one[1])
        changed = key != self._sweep_before
        self._sweep_before = key
        return one[1] if one is not None and changed and one[0] is mf else None

    def save_layout(self) -> None:
        """Keep the arrangement for the next start (unchanged if the view was never shown)."""
        if self._settled:
            self.panels.save_last()

    # ------------------------------------------------------------------ measurement shown
    def follow_selection(
        self, files: Sequence[MeasurementFile], current: MeasurementFile | None
    ) -> int:
        """Index of the measurement to show (-1: none).

        A new selection in the *Data* panel changes the measurement; otherwise the one chosen
        in the view stays.
        """
        chosen = selected_files(self.ctx.selection())
        key = tuple(id(mf) for mf in chosen)
        changed = key != self._selected_before
        self._selected_before = key
        if changed and not any(mf is current for mf in chosen):
            for mf in chosen:
                for k, other in enumerate(files):
                    if other is mf:
                        return k
        for k, other in enumerate(files):
            if other is current:
                return k
        return 0 if files else -1
