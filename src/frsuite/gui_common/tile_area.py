"""Tiles in four fixed places, with tabs, own windows and drop areas.

A :class:`TileArea` has two columns with two places each. A place holds one tile or several as
tabs; an empty place is not shown and its neighbour takes the room. The title bar moves all
tiles of a place, a tab moves only its own tile. While something is dragged, a drop area lies on
every place: released there the tiles join that place, released elsewhere they become an own
window.

Nothing changes its parent before the mouse button is released (a picture follows the mouse), so
the widget that got the press also gets the release, on every platform.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QCloseEvent,
    QColor,
    QGuiApplication,
    QMouseEvent,
    QPainter,
    QPaintEvent,
    QPalette,
    QPixmap,
    QResizeEvent,
)
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QSplitter,
    QStackedWidget,
    QTabBar,
    QVBoxLayout,
    QWidget,
)

from frsuite.gui_common.tile_bar import TileBar, TileFrame

__all__ = ["PLACES", "TileArea", "TileGroup"]

log = logging.getLogger(__name__)

PLACES = ("top left", "bottom left", "top right", "bottom right")
"""Names of the places; a place is given by its index."""

DRAG_OUT_PX = 25
"""Distance from the row of tabs at which a dragged tab leaves it."""
TARGET = QSize(190, 90)
"""Largest size of a drop area [px]."""
EDGE = 5
"""Width of the edge that changes the size of an own window [px]."""
SMALLEST = QSize(320, 220)
"""Smallest own window [px]."""


class _Picture(QWidget):
    """Picture of the dragged tiles that follows the mouse."""

    def __init__(self, parent: QWidget, picture: QPixmap) -> None:
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setWindowOpacity(0.7)
        self.picture = picture
        self.resize(picture.deviceIndependentSize().toSize())

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        QPainter(self).drawPixmap(0, 0, self.picture)


class _DropAreas(QWidget):
    """Shows the drop areas above everything else; the place under the mouse is filled."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(
            parent,
            Qt.WindowType.ToolTip
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowTransparentForInput
            | Qt.WindowType.WindowStaysOnTopHint,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.places: list[QRect] = []
        self.texts: list[str] = []
        self.target = -1

    @staticmethod
    def box(place: QRect) -> QRect:
        """Drop area in the middle of a place."""
        size = QSize(
            min(TARGET.width(), place.width() * 6 // 10),
            min(TARGET.height(), place.height() * 6 // 10),
        )
        box = QRect(QPoint(0, 0), size)
        box.moveCenter(place.center())
        return box

    def at(self, pos: QPoint) -> int:
        """Place whose drop area is at a point of the screen (-1: none)."""
        if not self.isVisible():
            return -1
        here = pos - self.geometry().topLeft()
        return next((i for i, p in enumerate(self.places) if self.box(p).contains(here)), -1)

    def paintEvent(self, _event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = self.palette().color(QPalette.ColorRole.Highlight)
        text = self.palette().color(QPalette.ColorRole.HighlightedText)
        for i, place in enumerate(self.places):
            if i == self.target:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor(color.red(), color.green(), color.blue(), 90))
                painter.drawRect(place.adjusted(3, 3, -3, -3))
            painter.setPen(text)
            painter.setBrush(
                QColor(color.red(), color.green(), color.blue(), 250 if i == self.target else 170)
            )
            box = self.box(place)
            painter.drawRoundedRect(box, 8, 8)
            painter.drawText(box, Qt.AlignmentFlag.AlignCenter, self.texts[i])


class _Tabs(QTabBar):
    """Row of tabs; a tab dragged away from the row is reported."""

    pulled = Signal(int, QPoint)
    moved_to = Signal(QPoint)
    dropped = Signal(QPoint)
    double = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.setShape(QTabBar.Shape.RoundedSouth)
        self.setMovable(True)
        self.setExpanding(False)
        self.setDrawBase(False)
        self._pressed = False
        self._dragging = False

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        super().mousePressEvent(event)
        left = event.button() == Qt.MouseButton.LeftButton
        self._pressed = left and self.tabAt(event.position().toPoint()) >= 0
        self._dragging = False

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        where = event.globalPosition().toPoint()
        if self._dragging:
            self.moved_to.emit(where)
            return
        away = not -DRAG_OUT_PX <= event.position().y() <= self.height() + DRAG_OUT_PX
        if self._pressed and away:
            end = QMouseEvent(  # Qt must not go on moving the tab in the row
                QEvent.Type.MouseButtonRelease,
                event.position(),
                event.globalPosition(),
                Qt.MouseButton.LeftButton,
                Qt.MouseButton.NoButton,
                event.modifiers(),
            )
            super().mouseReleaseEvent(end)
            self._dragging = True
            self.pulled.emit(self.currentIndex(), where)
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        self._pressed = False
        if self._dragging:
            self._dragging = False
            self.dropped.emit(event.globalPosition().toPoint())
            return
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        self._pressed = False
        index = self.tabAt(event.position().toPoint())
        if index >= 0:
            self.double.emit(index)

    def paintEvent(self, event: QPaintEvent) -> None:  # noqa: N802 - Qt API
        """Underline the tab in front; the style alone hardly shows it."""
        super().paintEvent(event)
        rect = self.tabRect(self.currentIndex())
        color = self.palette().color(QPalette.ColorRole.Highlight)
        line = QRect(rect.left() + 3, rect.bottom() - 2, rect.width() - 6, 3)
        QPainter(self).fillRect(line, color)


class _Edge(QWidget):
    """Edge or corner of an own window; dragging it changes the size."""

    def __init__(self, group: TileGroup, dx: int, dy: int) -> None:
        super().__init__(group)
        self.dx, self.dy = dx, dy
        shapes = Qt.CursorShape
        if dx and dy:
            shape = shapes.SizeFDiagCursor if dx == dy else shapes.SizeBDiagCursor
        else:
            shape = shapes.SizeHorCursor if dx else shapes.SizeVerCursor
        self.setCursor(shape)
        self._start: tuple[QPoint, QRect] | None = None

    def put(self, size: QSize) -> None:
        """Place for a window of this size."""
        w, h = size.width(), size.height()
        long_w, long_h = max(w - 4 * EDGE, 1), max(h - 4 * EDGE, 1)
        width = 2 * EDGE if self.dx and self.dy else EDGE if self.dx else long_w
        height = 2 * EDGE if self.dx and self.dy else EDGE if self.dy else long_h
        x = 0 if self.dx < 0 else w - width if self.dx > 0 else 2 * EDGE
        y = 0 if self.dy < 0 else h - height if self.dy > 0 else 2 * EDGE
        self.setGeometry(x, y, width, height)

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        self._start = (event.globalPosition().toPoint(), self.window().geometry())

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        if self._start is None:
            return
        start, rect = self._start
        way = event.globalPosition().toPoint() - start
        new = QRect(rect)
        low = SMALLEST.expandedTo(self.window().minimumSizeHint())
        if self.dx < 0:
            new.setLeft(min(rect.left() + way.x(), rect.right() + 1 - low.width()))
        elif self.dx > 0:
            new.setRight(max(rect.right() + way.x(), rect.left() - 1 + low.width()))
        if self.dy < 0:
            new.setTop(min(rect.top() + way.y(), rect.bottom() + 1 - low.height()))
        elif self.dy > 0:
            new.setBottom(max(rect.bottom() + way.y(), rect.top() - 1 + low.height()))
        self.window().setGeometry(new)

    def mouseReleaseEvent(self, _event: QMouseEvent) -> None:  # noqa: N802 - Qt API
        self._start = None


class TileGroup(QWidget):
    """Title bar, tiles and their tabs: the content of a place or an own window."""

    def __init__(self, area: TileArea, own_window: bool = False) -> None:
        """Create an empty group."""
        super().__init__(area)
        self.area = area
        self.own_window = own_window
        self.keys: list[str] = []
        self._normal: QRect | None = None  # geometry before Maximise
        self.bar = TileBar(self)
        self.stack = QStackedWidget()
        self.tabs = _Tabs()
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addWidget(self.bar)
        lay.addWidget(self.stack, 1)
        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 4, 0)
        row.addWidget(self.tabs, 1)
        lay.addLayout(row)
        self._edges: list[_Edge] = []
        if own_window:
            self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint)
            ways = [(x, y) for x in (-1, 0, 1) for y in (-1, 0, 1) if x or y]
            self._edges = [_Edge(self, x, y) for x, y in ways]
        self.tabs.currentChanged.connect(self._tab_chosen)
        self.tabs.tabMoved.connect(self._tab_moved)
        self.tabs.pulled.connect(self._pulled)
        self.tabs.moved_to.connect(area.drag_to)
        self.tabs.dropped.connect(area.drop)
        self.tabs.double.connect(self._tab_double)
        self.bar.show_state(own_window)

    # ------------------------------------------------------------------ tiles
    def current(self) -> str | None:
        """Tile in front."""
        i = self.stack.currentIndex()
        return self.keys[i] if 0 <= i < len(self.keys) else None

    def insert(self, index: int, key: str) -> None:
        """Add a tile as tab."""
        index = max(0, min(index, len(self.keys)))
        self.keys.insert(index, key)
        front = self.current() if len(self.keys) > 1 else key
        self.tabs.blockSignals(True)
        self.stack.insertWidget(index, self.area.frames[key])
        self.tabs.insertTab(index, self.area.titles[key])
        self.tabs.blockSignals(False)
        self.bring(front if front in self.keys else key)

    def take(self, key: str) -> None:
        """Remove a tile; its widget goes back to the area."""
        index = self.keys.index(key)
        front = self.current()
        near = self.keys[index + 1 :] + self.keys[:index][::-1]
        self.tabs.blockSignals(True)
        self.tabs.removeTab(index)
        self.tabs.blockSignals(False)
        frame = self.area.frames[key]
        self.stack.removeWidget(frame)
        frame.hide()
        frame.setParent(self.area)
        self.keys.remove(key)
        if near:
            self.bring(front if front in near else near[0])

    def bring(self, key: str | None) -> None:
        """Show a tile in front."""
        if key not in self.keys:
            return
        index = self.keys.index(key)
        self.tabs.blockSignals(True)
        self.tabs.setCurrentIndex(index)
        self.tabs.blockSignals(False)
        self.stack.setCurrentIndex(index)
        self.tabs.setVisible(len(self.keys) > 1)
        self.bar.title.setText(self.area.titles[key])
        self.setWindowTitle(self.area.titles[key])

    def _tab_chosen(self, index: int) -> None:
        if 0 <= index < len(self.keys):
            self.bring(self.keys[index])

    def _tab_moved(self, source: int, target: int) -> None:
        front = self.current()
        key = self.keys.pop(source)
        self.keys.insert(target, key)
        frame = self.area.frames[key]
        self.stack.removeWidget(frame)
        self.stack.insertWidget(target, frame)
        if front in self.keys:
            self.stack.setCurrentIndex(self.keys.index(front))
        self.area.remember_places()

    # ------------------------------------------------------------------ mouse and buttons
    def _pulled(self, index: int, where: QPoint) -> None:
        self.area.start_drag(self, [self.keys[index]], where)

    def _tab_double(self, index: int) -> None:
        key = self.keys[index]
        QTimer.singleShot(0, lambda: self.area.undock(key))

    def move_window(self) -> None:
        """Button or double click: all tiles into an own window, or back to their places."""
        keys = list(self.keys)
        if self.own_window:
            QTimer.singleShot(0, lambda: self.area.dock_back(*keys))
        else:
            QTimer.singleShot(0, lambda: self.area.undock(*keys))

    def close_current(self) -> None:
        """Switch the tile in front off."""
        key = self.current()
        if key is not None:
            QTimer.singleShot(0, lambda: self.area.set_shown(key, False))

    def maximise(self) -> None:
        """Fill the screen, or back to the size before."""
        if self._normal is not None:
            self.setGeometry(self._normal)
            self._normal = None
        else:
            self._normal = self.geometry()
            self.setGeometry(self.screen().availableGeometry())

    def grab_at(self, where: QPoint) -> QPoint:
        """Point of the window under the mouse; a maximised window gets its size back."""
        at = where - self.geometry().topLeft()
        if self._normal is not None:
            size, share = self._normal.size(), at.x() / max(self.width(), 1)
            self._normal = None
            self.resize(size)
            at = QPoint(round(size.width() * share), at.y())
        return at

    def normal_geometry(self) -> QRect:
        """Geometry without *Maximise*."""
        return self._normal or self.geometry()

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        """Keep the edges at their places."""
        super().resizeEvent(event)
        for edge in self._edges:
            edge.put(event.size())
            edge.raise_()

    def closeEvent(self, event: QCloseEvent) -> None:  # noqa: N802 - Qt API
        """Alt+F4 in an own window: the tiles go back to their places."""
        if self.own_window and self.keys:
            event.ignore()
            self.move_window()
        else:
            super().closeEvent(event)


class TileArea(QWidget):
    """Four places for tiles; keeps and restores the arrangement.

    Args:
        layout_file: JSON file with the last arrangement.
        parent: Parent widget.
    """

    switched = Signal(str, bool)
    """A tile was switched on or off (not: went behind another tab)."""

    def __init__(self, layout_file: Path, parent: QWidget | None = None) -> None:
        """Create empty places."""
        super().__init__(parent)
        self.layout_file = layout_file
        self.titles: dict[str, str] = {}
        self.frames: dict[str, TileFrame] = {}
        self.home: dict[str, tuple[int, int]] = {}  # place and position in its row of tabs
        self.windows: list[TileGroup] = []
        self.columns = 0.5
        self.rows = [0.5, 0.5]
        self._default: dict[str, Any] = {}
        self.places = [TileGroup(self) for _ in PLACES]
        self._row = QSplitter(Qt.Orientation.Horizontal)
        self._cols = [QSplitter(Qt.Orientation.Vertical) for _ in range(2)]
        for k, col in enumerate(self._cols):
            for group in self.places[2 * k : 2 * k + 2]:
                col.addWidget(group)
            col.setChildrenCollapsible(False)
            col.splitterMoved.connect(self._shares_changed)
            self._row.addWidget(col)
        self._row.setChildrenCollapsible(False)
        self._row.splitterMoved.connect(self._shares_changed)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self._row)
        self._keys: list[str] = []  # what is dragged
        self._from: TileGroup | None = None
        self._grip = QPoint()
        self._start = QPoint()
        self._picture: _Picture | None = None
        self._areas = _DropAreas(self)
        self._sizes_timer = QTimer(self)
        self._sizes_timer.setSingleShot(True)
        self._sizes_timer.timeout.connect(self._apply_shares)

    # ------------------------------------------------------------------ set up
    def add(self, key: str, title: str, widget: QWidget) -> None:
        """Add a tile; :meth:`arrange` puts it into its place."""
        self.titles[key] = title
        frame = TileFrame(widget)
        frame.hide()
        frame.setParent(self)
        self.frames[key] = frame

    def arrange(
        self,
        places: Sequence[Sequence[str]],
        columns: float = 0.5,
        rows: tuple[float, float] = (0.5, 0.5),
        off: Iterable[str] = (),
    ) -> None:
        """First arrangement.

        Args:
            places: Tiles per place (see :data:`PLACES`), the first one in front.
            columns: Share of the left column in the width.
            rows: Share of the upper place in the height of each column.
            off: Tiles that are switched off.
        """
        off = set(off)
        self._default = {
            "places": [
                {"tiles": [k for k in keys if k not in off], "front": keys[0] if keys else ""}
                for keys in places
            ],
            "home": {k: [p, i] for p, keys in enumerate(places) for i, k in enumerate(keys)},
            "off": sorted(off),
            "columns": columns,
            "rows": list(rows),
        }
        self.reset()

    def reset(self) -> None:
        """Back to the first arrangement."""
        self._apply(self._default)

    # ------------------------------------------------------------------ state
    def group_of(self, key: str) -> TileGroup | None:
        """Place or window with a tile (``None``: switched off)."""
        return next((g for g in (*self.places, *self.windows) if key in g.keys), None)

    def is_on(self, key: str) -> bool:
        """True if a tile is switched on, also behind another tab or as own window."""
        return self.group_of(key) is not None

    def is_window(self, key: str) -> bool:
        """True if a tile is in an own window."""
        group = self.group_of(key)
        return group is not None and group.own_window

    def in_front(self, key: str) -> bool:
        """True if a tile is switched on and not behind another tab."""
        group = self.group_of(key)
        return group is not None and group.current() == key

    def tab_mates(self, key: str) -> set[str]:
        """The other tiles in the same row of tabs."""
        group = self.group_of(key)
        return set(group.keys) - {key} if group else set()

    # ------------------------------------------------------------------ actions
    def bring(self, key: str) -> None:
        """Show a tile in front of its tabs if it is switched on."""
        group = self.group_of(key)
        if group is not None:
            group.bring(key)
            if group.own_window:
                group.raise_()

    def show_tile(self, key: str) -> None:
        """Switch a tile on and show it in front."""
        self.set_shown(key, True)
        self.bring(key)

    def set_shown(self, key: str, on: bool) -> None:
        """Switch a tile on (in its place of the view) or off."""
        if on == self.is_on(key):
            return
        if on:
            self._put_home(key)
            self.bring(key)
        else:
            self._take(key)
        self._tidy()
        self.switched.emit(key, on)

    def undock(self, *keys: str, at: QRect | None = None) -> None:
        """Put tiles together into one own window."""
        group = self.group_of(keys[0])
        if group is None:
            return
        front = group.current()
        if at is None:
            size = group.size().expandedTo(QSize(640, 420))
            at = QRect(group.mapToGlobal(QPoint(30, 30)), size)
        window = self._window(at)
        self._move(keys, window, front)
        window.show()
        window.raise_()

    def dock_back(self, *keys: str) -> None:
        """Bring tiles back to their places, in front of their tabs."""
        group = self.group_of(keys[0])
        front = group.current() if group else None
        for key in sorted(keys, key=lambda k: self.home[k]):
            if self.is_on(key):
                self._take(key)
                self._put_home(key)
                self.bring(key)
        if front in keys and front is not None:
            self.bring(front)
        self._tidy()

    def put(self, keys: Sequence[str], place: int) -> None:
        """Put tiles into a place, behind the tabs that are there."""
        group = self.group_of(keys[0])
        self._move(keys, self.places[place], group.current() if group else None)

    def _move(self, keys: Sequence[str], target: TileGroup, front: str | None) -> None:
        for key in keys:
            if key not in target.keys:
                self._take(key)
                target.insert(len(target.keys), key)
        target.bring(front if front in keys else keys[0])
        self._tidy()

    def _take(self, key: str) -> None:
        group = self.group_of(key)
        if group is not None:
            group.take(key)

    def _put_home(self, key: str) -> None:
        place, index = self.home[key]
        group = self.places[place]
        # behind the tiles that were left of it, whatever else is there now
        left = [i for i, k in enumerate(group.keys) if self.home[k] < (place, index)]
        group.insert(max(left) + 1 if left else 0, key)

    def _window(self, rect: QRect) -> TileGroup:
        window = TileGroup(self, own_window=True)
        window.setGeometry(self._on_screen(rect))
        self.windows.append(window)
        return window

    @staticmethod
    def _on_screen(rect: QRect) -> QRect:
        """Move a window whose title could not be reached (screen gone) to the main screen."""
        title = QRect(rect.left(), rect.top(), rect.width(), 30)
        for screen in QGuiApplication.screens():
            seen = screen.availableGeometry().intersected(title)
            if seen.width() >= 80 and seen.height() >= 15:
                return rect
        free = QGuiApplication.primaryScreen().availableGeometry()
        size = rect.size().boundedTo(free.size())
        return QRect(free.center() - QPoint(size.width() // 2, size.height() // 2), size)

    def remember_places(self) -> None:
        """Keep where every tile in the view is, for the way back."""
        for p, group in enumerate(self.places):
            for i, key in enumerate(group.keys):
                self.home[key] = (p, i)

    def _tidy(self) -> None:
        """Hide empty places and drop empty windows."""
        self.remember_places()
        for window in [w for w in self.windows if not w.keys]:
            self.windows.remove(window)
            window.hide()
            window.deleteLater()
        for group in self.places:
            group.setVisible(bool(group.keys))
        for k, col in enumerate(self._cols):
            col.setVisible(any(g.keys for g in self.places[2 * k : 2 * k + 2]))
        self._apply_shares()
        self._sizes_timer.start(0)  # again when the layout knows the new minimum sizes

    # ------------------------------------------------------------------ sizes
    def _apply_shares(self) -> None:
        for splitter, share in zip(
            (self._row, *self._cols), (self.columns, *self.rows), strict=True
        ):
            splitter.setSizes([round(1000 * share), round(1000 * (1 - share))])

    def _shares_changed(self, _pos: int, _index: int) -> None:
        def share(splitter: QSplitter, old: float) -> float:
            a, b = splitter.sizes()
            return a / (a + b) if a and b else old

        self.columns = share(self._row, self.columns)
        self.rows = [share(c, r) for c, r in zip(self._cols, self.rows, strict=True)]

    def resizeEvent(self, event: QResizeEvent) -> None:  # noqa: N802 - Qt API
        """Keep the shares of the places."""
        super().resizeEvent(event)
        self._sizes_timer.start(0)

    def place_rects(self) -> list[QRect]:
        """Rectangles of the places; an empty place gets the half its neighbour would give."""
        whole = self.rect()

        def cut(first: bool, second: bool, a: QRect, b: QRect, wide: bool, r: QRect) -> list[QRect]:
            if first and second:
                return [a, b]
            if wide:
                half = r.width() // 2
                return [r.adjusted(0, 0, -half, 0), r.adjusted(half, 0, 0, 0)]
            half = r.height() // 2
            return [r.adjusted(0, 0, 0, -half), r.adjusted(0, half, 0, 0)]

        def rect(widget: QWidget) -> QRect:
            return QRect(widget.mapTo(self, QPoint(0, 0)), widget.size())

        full = [bool(g.keys) for g in self.places]
        left, right = self._cols
        columns = cut(full[0] or full[1], full[2] or full[3], rect(left), rect(right), True, whole)
        out: list[QRect] = []
        for k, col in enumerate(columns):
            a, b = self.places[2 * k : 2 * k + 2]
            out += cut(full[2 * k], full[2 * k + 1], rect(a), rect(b), False, col)
        return out

    # ------------------------------------------------------------------ dragging
    def start_drag(self, group: TileGroup, keys: Sequence[str], where: QPoint) -> None:
        """Tiles follow the mouse from now on: the whole window or a picture of the tiles."""
        self._end_drag()
        self._keys, self._from, self._start = list(keys), group, where
        if group.own_window and len(keys) == len(group.keys):
            self._grip = group.grab_at(where)
            group.setWindowOpacity(0.75)
        else:
            whole = len(keys) == len(group.keys)
            shown = group if whole else group.stack
            self._grip = where - shown.mapToGlobal(QPoint(0, 0)) if whole else QPoint(80, 12)
            self._picture = _Picture(self, shown.grab())
        if self.isVisible() and not self.window().isMinimized():
            here = group if not group.own_window else None
            self._areas.places = self.place_rects()
            self._areas.texts = [
                "Back here" if g is here else "Add as tab" if g.keys else "Place here"
                for g in self.places
            ]
            self._areas.setGeometry(QRect(self.mapToGlobal(QPoint(0, 0)), self.size()))
        self.drag_to(where)
        if self._picture is not None:
            self._picture.show()
        if self.isVisible() and not self.window().isMinimized():
            self._areas.show()
            self._areas.raise_()
            self.drag_to(where)

    def drag_to(self, where: QPoint) -> None:
        """The mouse moved."""
        if self._from is None:
            return
        moved: QWidget = self._picture or self._from
        moved.move(where - self._grip)
        target = self._areas.at(where)
        if target != self._areas.target:
            self._areas.target = target
            self._areas.update()

    def drop(self, where: QPoint) -> None:
        """The button was released: into a place, or as own window."""
        group, keys = self._from, self._keys
        if group is None:
            return
        self.drag_to(where)
        target = self._areas.at(where)
        picture = self._picture
        rect = picture.geometry() if picture is not None else QRect()
        self._end_drag()
        # let go close to where it was picked up: not meant as a move
        near = (where - self._start).manhattanLength() < 2 * QApplication.startDragDistance()

        def finish() -> None:
            here = [k for k in keys if k in group.keys]
            if not here:
                return
            if target >= 0:
                if self.places[target] is not group:
                    self.put(here, target)
            elif picture is not None and not near:
                self.undock(*here, at=QRect(rect.topLeft(), rect.size().expandedTo(SMALLEST)))

        QTimer.singleShot(0, finish)  # the pressed widget may go to another window

    def cancel_drag(self) -> None:
        """Forget the drag; an own window stays where it is."""
        self._end_drag()

    def _end_drag(self) -> None:
        if self._from is not None:
            self._from.setWindowOpacity(1.0)
        self._from, self._keys = None, []
        self._areas.target = -1
        self._areas.hide()
        if self._picture is not None:
            self._picture.hide()
            self._picture.deleteLater()
            self._picture = None

    # ------------------------------------------------------------------ persistence
    def _capture(self) -> dict[str, Any]:
        def group(g: TileGroup) -> dict[str, Any]:
            return {"tiles": list(g.keys), "front": g.current() or ""}

        def rect(r: QRect) -> list[int]:
            return [r.x(), r.y(), r.width(), r.height()]

        return {
            "places": [group(g) for g in self.places],
            "windows": [{**group(w), "rect": rect(w.normal_geometry())} for w in self.windows],
            "home": {k: [place, index] for k, (place, index) in self.home.items()},
            "off": [k for k in self.titles if not self.is_on(k)],
            "columns": round(self.columns, 4),
            "rows": [round(r, 4) for r in self.rows],
        }

    def _apply(self, data: dict[str, Any]) -> None:
        """Arrange the tiles; unknown ones are ignored, missing ones go to their first place."""
        before = {k for k in self.titles if self.is_on(k)}
        for key in before:
            self._take(key)
        first = {k: (int(v[0]), int(v[1])) for k, v in self._default["home"].items()}
        self.home = dict(first)
        for key, (place, index) in data["home"].items():
            if key in first and 0 <= int(place) < len(PLACES):
                self.home[key] = (int(place), int(index))
        self.columns = min(max(float(data["columns"]), 0.05), 0.95)
        self.rows = [min(max(float(r), 0.05), 0.95) for r in data["rows"]][:2]
        groups: list[tuple[TileGroup, dict[str, Any]]] = []
        groups.extend(zip(self.places, data["places"], strict=True))
        for entry in data.get("windows", []):
            if any(k in first for k in entry["tiles"]):
                groups.append((self._window(QRect(*map(int, entry["rect"]))), entry))
        for group, entry in groups:
            for key in entry["tiles"]:
                if key in first and not self.is_on(key):
                    group.insert(len(group.keys), key)
        for key in first:
            if key not in data["off"] and not self.is_on(key):
                self._put_home(key)
        for group, entry in groups:
            group.bring(
                entry["front"] if entry["front"] in group.keys else next(iter(group.keys), None)
            )
        self._tidy()
        for key in self.titles:
            if self.is_on(key) != (key in before):
                self.switched.emit(key, self.is_on(key))

    def save_last(self) -> None:
        """Save the arrangement for the next start."""
        self.layout_file.parent.mkdir(parents=True, exist_ok=True)
        self.layout_file.write_text(json.dumps(self._capture(), indent=1), encoding="utf-8")

    def restore_last(self) -> bool:
        """Restore the saved arrangement; own windows are opened by :meth:`open_windows`."""
        try:
            data = json.loads(self.layout_file.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or "places" not in data:  # file of an older version
                return False
            self._apply(data)
        except OSError:
            return False
        except (ValueError, KeyError, TypeError, IndexError, AttributeError) as exc:
            log.warning("Tiles cannot be restored: %s", exc)
            self.reset()
            return False
        return True

    def open_windows(self) -> None:
        """Show the own windows (they wait until the view is shown first)."""
        for window in self.windows:
            window.show()
