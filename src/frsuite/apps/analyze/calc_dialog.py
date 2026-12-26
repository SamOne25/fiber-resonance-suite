"""Dialog "How was this calculated?" for the visible analysis view (decision E11).

Shows the calculation of the view itself (e.g. the fits of *Trend / threshold*) and, for a
chosen sweep of the selection, every step from the spectrum to the peak power with method,
formula, parameters, intermediate values and warnings (see :mod:`.explain`). Links lead to the
matching chapter of the calculation reference in the help panel.
"""

from __future__ import annotations

import html
from collections.abc import Callable

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from frsuite.apps.analyze.base import AnalysisPage
from frsuite.apps.analyze.compute import evaluate, sweep_label
from frsuite.apps.analyze.explain import Explanation, explain_sweep, to_html, to_text
from frsuite.gui_common.help_panel import slug
from frsuite.gui_common.plot_help import PLOTS_DOC

__all__ = ["MAX_SWEEPS", "CalculationDialog", "open_help_link"]

MAX_SWEEPS = 2000
"""At most this many sweeps are offered in the selection box."""


def open_help_link(url: QUrl, show_help: Callable[[str, str], None] | None) -> bool:
    """Open a ``help:<file>#<anchor>`` link in the help panel; returns True if handled."""
    if url.scheme() != "help" or show_help is None:
        return False
    show_help(url.path(), url.fragment())
    return True


class CalculationDialog(QDialog):
    """Explanation of the visible view and of one selected sweep."""

    def __init__(
        self,
        page: AnalysisPage,
        show_help: Callable[[str, str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Create the dialog for the visible view ``page``."""
        super().__init__(parent)
        self.page = page
        self.show_help = show_help
        self.setWindowTitle(f"How was this calculated? - {page.title}")
        self.resize(760, 720)
        self.refs = page.ctx.selection()[:MAX_SWEEPS]
        self.sweep = QComboBox()
        for mf, i in self.refs:
            self.sweep.addItem(sweep_label(mf, i))
        self.browser = QTextBrowser()
        self.browser.setOpenLinks(False)
        self.browser.anchorClicked.connect(self._link)
        copy = QPushButton("Copy as text")
        copy.clicked.connect(self.copy)
        ref = QPushButton("Calculation reference ...")
        ref.setEnabled(show_help is not None)
        ref.clicked.connect(lambda: show_help("calculations.md", "") if show_help else None)
        top = QHBoxLayout()
        top.addWidget(QLabel("Sweep:"))
        top.addWidget(self.sweep, 1)
        top.addWidget(copy)
        top.addWidget(ref)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        lay = QVBoxLayout(self)
        lay.addLayout(top)
        lay.addWidget(self.browser, 1)
        lay.addWidget(buttons)
        self.sweep.currentIndexChanged.connect(lambda _i: self.show_explanation())
        self.show_explanation()

    def sections(self) -> list[Explanation]:
        """Explanation of the view and of the chosen sweep."""
        out = list(self.page.explain_view())
        k = self.sweep.currentIndex()
        if 0 <= k < len(self.refs):
            mf, i = self.refs[k]
            out += explain_sweep(evaluate(mf, i, self.page.ctx.params), self.page.ctx.params)
        return out

    def show_explanation(self) -> None:
        """Render the explanation."""
        sections = self.sections()
        text = (
            to_html(sections, links=self.show_help is not None)
            if sections
            else "<p>Select sweeps in the <i>Data</i> panel first.</p>"
        )
        self.browser.setHtml(self._plot_links() + text)

    def _plot_links(self) -> str:
        """Links to the explanation of every plot of the view."""
        topics = self.page.help_topics()
        if self.show_help is None or not topics:
            return ""
        links = " · ".join(
            f"<a href='help:{PLOTS_DOC}#{slug(t)}'>{html.escape(t)}</a>" for t in topics
        )
        return f"<h3>Plots of this view</h3><p>{links}</p>"

    def copy(self) -> str:
        """Copy the explanation as text; returns it."""
        text = to_text(self.sections())
        QGuiApplication.clipboard().setText(text)
        return text

    def _link(self, url: QUrl) -> None:
        open_help_link(url, self.show_help)
