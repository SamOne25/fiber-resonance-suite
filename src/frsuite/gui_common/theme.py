"""Colour theme (light, dark or like the operating system)."""

from __future__ import annotations

from PySide6.QtGui import QColor, QPalette
from PySide6.QtWidgets import QAbstractButton, QApplication

__all__ = ["apply_theme", "show_pressed"]

_DARK = {
    QPalette.ColorRole.Window: "#2b2b2b",
    QPalette.ColorRole.WindowText: "#e6e6e6",
    QPalette.ColorRole.Base: "#1f1f1f",
    QPalette.ColorRole.AlternateBase: "#2b2b2b",
    QPalette.ColorRole.ToolTipBase: "#3a3a3a",
    QPalette.ColorRole.ToolTipText: "#e6e6e6",
    QPalette.ColorRole.Text: "#e6e6e6",
    QPalette.ColorRole.Button: "#353535",
    QPalette.ColorRole.ButtonText: "#e6e6e6",
    QPalette.ColorRole.BrightText: "#ff6b6b",
    QPalette.ColorRole.Highlight: "#2f6fb3",
    QPalette.ColorRole.HighlightedText: "#ffffff",
    QPalette.ColorRole.Link: "#6aa9ff",
    QPalette.ColorRole.PlaceholderText: "#8c8c8c",
}

_DEFAULT_PALETTE: QPalette | None = None


def apply_theme(app: QApplication, theme: str) -> None:
    """Apply ``system``, ``light`` or ``dark``."""
    global _DEFAULT_PALETTE
    if _DEFAULT_PALETTE is None:
        _DEFAULT_PALETTE = QPalette(app.palette())
    app.setStyle("Fusion")
    if theme == "dark":
        pal = QPalette()
        for role, color in _DARK.items():
            pal.setColor(role, QColor(color))
        pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.ButtonText, QColor("#7a7a7a"))
        pal.setColor(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text, QColor("#7a7a7a"))
        app.setPalette(pal)
    elif theme == "light":
        app.setPalette(app.style().standardPalette())
    else:
        app.setPalette(_DEFAULT_PALETTE)


def show_pressed(button: QAbstractButton) -> None:
    """Colour a button while it is checked (in the dark theme this can hardly be seen)."""

    def update(on: bool) -> None:
        pal = QPalette()
        if on:
            pal.setColor(QPalette.ColorRole.Button, pal.color(QPalette.ColorRole.Highlight))
            pal.setColor(
                QPalette.ColorRole.ButtonText, pal.color(QPalette.ColorRole.HighlightedText)
            )
        button.setPalette(pal)

    button.toggled.connect(update)
    update(button.isChecked())
