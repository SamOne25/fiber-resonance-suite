"""BETA badge and the "Report a problem" dialog."""

from __future__ import annotations

from collections.abc import Iterable

from PySide6.QtCore import QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QPlainTextEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from frsuite.core.project import BETA_FEATURES, ISSUES_URL, new_issue_url, report_text
from frsuite.gui_common.tooltips import set_tip

__all__ = ["ReportDialog", "beta_badge"]


def beta_badge(feature: str) -> QLabel:
    """Small orange BETA label with the reason as tooltip.

    Args:
        feature: Key of :data:`~frsuite.core.project.BETA_FEATURES`.
    """
    info = BETA_FEATURES[feature]
    label = QLabel(info.level)
    background, color = ("#fff4df", "#8a5a00") if info.level == "BETA" else ("#fde4e1", "#a00000")
    label.setStyleSheet(
        f"background: {background}; color: {color}; border: 1px solid {color}; border-radius: 3px; "
        "padding: 0px 4px; font-weight: bold;"
    )
    label.setFixedHeight(20)
    set_tip(label, "beta.badge", extra=f"**{info.title}**: {info.reason}")
    return label


class ReportDialog(QDialog):
    """Shows the report text; opens a prefilled GitHub issue in the browser.

    Args:
        instruments: Connected instruments (labels and profile versions).
        error: Error message, if the dialog was opened from one.
        text: Other text instead of the error report.
        title: Title of the issue.
    """

    def __init__(
        self,
        instruments: Iterable[str] = (),
        error: str = "",
        parent: QWidget | None = None,
        *,
        text: str = "",
        title: str = "",
    ) -> None:
        """Create the dialog."""
        super().__init__(parent)
        self.setWindowTitle(title or "Report a problem")
        self.title = title
        intro = QLabel(
            "Please fill in the text below. <b>Open on GitHub</b> opens your browser with "
            "this text; nothing is sent before you submit it there (a GitHub account is "
            "needed). The log helps a lot: <i>Tools → Log → Save as ...</i>, then "
            "drag the file into the report. It can contain folder names and instrument addresses."
        )
        intro.setWordWrap(True)
        self.text = QPlainTextEdit(text or report_text(instruments, error))
        set_tip(self.text, "beta.report_text")
        link = QLabel(f'<a href="{ISSUES_URL}">{ISSUES_URL}</a>')
        link.setOpenExternalLinks(True)
        self.copy_btn = QPushButton("Copy text")
        set_tip(self.copy_btn, "beta.report_copy")
        self.open_btn = QPushButton("Open on GitHub")
        set_tip(self.open_btn, "beta.report_open")
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.addButton(self.copy_btn, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.addButton(self.open_btn, QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        self.copy_btn.clicked.connect(self.copy)
        self.open_btn.clicked.connect(self.open_browser)
        lay = QVBoxLayout(self)
        lay.addWidget(intro)
        lay.addWidget(self.text, 1)
        lay.addWidget(link)
        lay.addWidget(buttons)
        self.resize(620, 460)

    def copy(self) -> None:
        """Copy the text to the clipboard."""
        QGuiApplication.clipboard().setText(self.text.toPlainText())

    def open_browser(self) -> None:
        """Open a new issue with the text in the browser."""
        QDesktopServices.openUrl(QUrl(new_issue_url(self.text.toPlainText(), self.title)))
