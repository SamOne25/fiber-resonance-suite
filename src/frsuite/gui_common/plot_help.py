"""The button "?" in the corner of a plot: opens the explanation of this plot in the help.

Every plot has one section in ``docs/plots.md``: what is drawn, how the values are calculated or
fitted, and the limits. :func:`add_plot_help` connects a plot with its section. The button looks
for ``show_help(document, anchor)`` in the widgets around it, so it works in every tab and also
in a plot that was undocked into its own window.
"""

from __future__ import annotations

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QToolButton, QWidget

from frsuite.gui_common.tooltips import set_tip

__all__ = ["PLOTS_DOC", "PlotHelpButton", "add_plot_help", "plot_topics"]

PLOTS_DOC = "plots.md"
"""Document with one section per plot."""


class PlotHelpButton(QToolButton):
    """Small "?" in the upper left (or right) corner of a plot."""

    def __init__(self, plot: QWidget, topic: str, right: bool = False) -> None:
        """Create the button on ``plot``; ``topic`` is a heading of :data:`PLOTS_DOC`."""
        super().__init__(plot)
        self.topic = topic
        self._right = right
        self.setText("?")
        self.setFixedSize(16, 16)
        self.setAutoRaise(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setAccessibleName(f"Explain this plot: {topic}")
        set_tip(self, "plot.help")
        self.clicked.connect(self.open_help)
        self.move(1, 1)
        if right:
            plot.installEventFilter(self)

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        """Stay in the right corner."""
        if event.type() == QEvent.Type.Resize and isinstance(obj, QWidget):
            self.move(obj.width() - self.width() - 1, 1)
        return False

    def open_help(self) -> bool:
        """Show the section of this plot; False if there is no help panel around it."""
        w = self.parentWidget()
        while w is not None:
            show = getattr(w, "show_help", None)
            if callable(show):
                show(PLOTS_DOC, self.topic)
                return True
            w = w.parentWidget()
        return False


def add_plot_help(plot: QWidget, topic: str, right: bool = False) -> PlotHelpButton:
    """Give a plot its "?" button."""
    return PlotHelpButton(plot, topic, right)


def plot_topics(widget: QWidget) -> list[str]:
    """Sections of all plots inside a widget."""
    return list(dict.fromkeys(b.topic for b in widget.findChildren(PlotHelpButton)))
