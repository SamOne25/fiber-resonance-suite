"""Help panel: the user guide, the calculation reference and the other documents in the program.

The documents are the Markdown files of ``docs/`` (one source for GitHub and the program).
In a source checkout they are read from ``<repository>/docs``; the wheel contains them as
``frsuite/docs`` (``force-include`` in ``pyproject.toml``).

Left: search field and the table of contents (documents with their headings). Right: the
rendered document. The search finds every section whose heading or text contains all words.
Links between the documents (``calculations.md#…``) open in the panel, web links in the
browser. :meth:`HelpPanel.show_topic` is used for context help (F1) and by the
"How was this calculated?" view.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QTextBlock, QTextCursor, QTextDocument
from PySide6.QtWidgets import (
    QLabel,
    QLineEdit,
    QSplitter,
    QTextBrowser,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

import frsuite
from frsuite.gui_common.tooltips import set_tip

__all__ = [
    "DOCUMENTS",
    "HelpPanel",
    "Section",
    "docs_dir",
    "parse_sections",
    "search_sections",
    "slug",
]

DOCUMENTS: tuple[tuple[str, str], ...] = (
    ("user_guide.md", "User guide"),
    ("plots.md", "Plots explained"),
    ("calculations.md", "Calculations"),
    ("file_format.md", "File format"),
    ("metadata_schema.md", "Metadata schema"),
    ("device_profiles.md", "Device profiles"),
    ("instruments.md", "Common instruments"),
    ("developer_guide.md", "Developer guide"),
    ("architecture.md", "Architecture"),
    ("decisions.md", "Design decisions"),
)
"""Documents shown in the help panel: (file in docs/, title)."""


def docs_dir() -> Path | None:
    """Folder with the documents (installed package or source checkout)."""
    pkg = Path(frsuite.__file__).resolve().parent
    for cand in (pkg / "docs", pkg.parents[1] / "docs"):
        if (cand / "user_guide.md").is_file():
            return cand
    return None


@dataclass(frozen=True)
class Section:
    """One heading of a document with the text below it (up to the next heading)."""

    doc: str
    title: str
    level: int
    text: str


_HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")


def plain(text: str) -> str:
    """Heading text without Markdown markup (as Qt shows it)."""
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    t = t.replace("`", "").replace("**", "").replace("__", "")
    return re.sub(r"\s+", " ", t).strip()


def slug(text: str) -> str:
    """GitHub-style anchor of a heading (``## 1. Peak`` → ``1-peak``)."""
    t = plain(text).lower()
    t = "".join(c for c in t if c.isalnum() or c in " -_")
    return t.strip().replace(" ", "-")


def parse_sections(doc: str, markdown: str) -> list[Section]:
    """Split a Markdown document at its headings (code blocks are not searched for headings)."""
    out: list[Section] = []
    title, level = "", 0
    buf: list[str] = []
    in_code = False
    for line in markdown.splitlines():
        if line.lstrip().startswith("```"):
            in_code = not in_code
        m = None if in_code else _HEADING.match(line)
        if m:
            if title or buf:
                out.append(Section(doc, title, level, "\n".join(buf)))
            title, level, buf = plain(m.group(2)), len(m.group(1)), []
        else:
            buf.append(line)
    if title or buf:
        out.append(Section(doc, title, level, "\n".join(buf)))
    return out


def search_sections(sections: Sequence[Section], query: str) -> list[Section]:
    """Sections whose heading or text contains every word of the query (case ignored)."""
    words = [w.lower() for w in query.split() if w.strip()]
    if not words:
        return []
    out = []
    for s in sections:
        hay = (s.title + "\n" + s.text).lower()
        if all(w in hay for w in words):
            out.append(s)
    return out


class HelpPanel(QWidget):
    """Table of contents, search and document view."""

    def __init__(self, folder: Path | None = None, parent: QWidget | None = None) -> None:
        """Create the panel (documents from ``folder``, default :func:`docs_dir`)."""
        super().__init__(parent)
        self.setObjectName("HelpPanel")
        self.folder = folder if folder is not None else docs_dir()
        self.texts: dict[str, str] = {}
        self.sections: list[Section] = []
        self.current_doc = ""
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search the help ...")
        self.search.setClearButtonEnabled(True)
        set_tip(self.search, "help.search")
        self.toc = QTreeWidget()
        self.toc.setHeaderHidden(True)
        self.view = QTextBrowser()
        self.view.setOpenLinks(False)
        self.view.anchorClicked.connect(self._link)
        self.status = QLabel("")
        self.status.setStyleSheet("color: gray;")
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self.search)
        ll.addWidget(self.toc, 1)
        ll.addWidget(self.status)
        split = QSplitter(Qt.Orientation.Horizontal)
        split.addWidget(left)
        split.addWidget(self.view)
        split.setSizes([230, 620])
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 4, 4, 4)
        lay.addWidget(split)
        self._load()
        self._fill_toc()
        self.search.textChanged.connect(self._search)
        self.toc.itemClicked.connect(self._clicked)
        self.toc.itemActivated.connect(self._clicked)
        if self.texts:
            self.show_topic(DOCUMENTS[0][0])
        else:
            self.view.setHtml(
                "<p>The help documents were not found. They are in the <code>docs</code> "
                "folder of the source code and on "
                "<a href='https://github.com/SamOne25/fiber-resonance-suite/tree/main/docs'>GitHub</a>.</p>"
            )

    # ------------------------------------------------------------------ content
    def _load(self) -> None:
        if self.folder is None:
            return
        for name, _title in DOCUMENTS:
            path = self.folder / name
            try:
                text = path.read_text(encoding="utf-8")
            except OSError:
                continue
            self.texts[name] = text
            self.sections += [s for s in parse_sections(name, text) if s.title]

    def _fill_toc(self) -> None:
        self.toc.clear()
        for name, title in DOCUMENTS:
            if name not in self.texts:
                continue
            top = QTreeWidgetItem([title])
            top.setData(0, Qt.ItemDataRole.UserRole, (name, ""))
            self.toc.addTopLevelItem(top)
            parent_l2: QTreeWidgetItem | None = None
            for s in self.sections:
                if s.doc != name or s.level == 1 or s.level > 3:
                    continue
                item = QTreeWidgetItem([s.title])
                item.setData(0, Qt.ItemDataRole.UserRole, (name, s.title))
                if s.level == 2 or parent_l2 is None:
                    top.addChild(item)
                    parent_l2 = item
                else:
                    parent_l2.addChild(item)
        self.status.setText("")

    def _search(self, query: str) -> None:
        if not query.strip():
            self._fill_toc()
            return
        hits = search_sections(self.sections, query)
        self.toc.clear()
        titles = dict(DOCUMENTS)
        for s in hits:
            item = QTreeWidgetItem([f"{s.title}  ({titles.get(s.doc, s.doc)})"])
            item.setData(0, Qt.ItemDataRole.UserRole, (s.doc, s.title))
            self.toc.addTopLevelItem(item)
        self.status.setText(f"{len(hits)} section(s) found")

    def _clicked(self, item: QTreeWidgetItem, _col: int = 0) -> None:
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data:
            self.show_topic(str(data[0]), str(data[1]))
            words = self.search.text().split()
            if words:
                self.view.find(words[0])

    # ------------------------------------------------------------------ navigation
    def show_topic(self, doc: str, heading: str = "", after: str = "") -> bool:
        """Show a document, scrolled to a heading.

        Args:
            doc: File name in docs/ (e.g. ``user_guide.md``).
            heading: Heading text or GitHub anchor (slug); empty = top of the document.
            after: Only look for ``heading`` below this heading (for headings that occur
                more than once, e.g. "Frequency scan" in measuring and in analysis).

        Returns:
            True if the document (and the heading, if given) was found.
        """
        doc = Path(doc).name
        if doc not in self.texts:
            return False
        if doc != self.current_doc:
            self.view.setMarkdown(self.texts[doc])
            self.current_doc = doc
        if not heading:
            self.view.verticalScrollBar().setValue(0)
            return True
        block = self._find_heading(heading, after)
        if block is None:
            return False
        rect = self.view.document().documentLayout().blockBoundingRect(block)
        self.view.verticalScrollBar().setValue(int(rect.top()))
        self.view.setTextCursor(QTextCursor(block))
        return True

    def _find_heading(self, heading: str, after: str = "") -> QTextBlock | None:
        want_text, want_slug = plain(heading).lower(), slug(heading)
        after_text = plain(after).lower()
        document: QTextDocument = self.view.document()
        block = document.begin()
        armed = not after
        while block.isValid():
            if block.blockFormat().headingLevel() > 0:
                text = block.text().strip()
                low = text.lower()
                if not armed and low == after_text:
                    armed = True
                elif armed and (
                    low == want_text
                    or slug(text) == want_slug
                    or (want_slug and slug(text).startswith(want_slug))
                ):
                    return block
            block = block.next()
        return None

    def current_heading(self) -> str:
        """Text of the heading at the top of the view (for tests and context help)."""
        cursor = self.view.cursorForPosition(self.view.viewport().rect().topLeft())
        block = cursor.block()
        while block.isValid() and block.blockFormat().headingLevel() == 0:
            block = block.previous()
        return block.text() if block.isValid() else ""

    def _link(self, url: QUrl) -> None:
        if url.scheme() in ("http", "https", "mailto"):
            QDesktopServices.openUrl(url)
            return
        path = url.path() or self.current_doc
        name = Path(path).name
        if name.endswith(".md") and name in self.texts:
            self.show_topic(name, url.fragment())
        elif not url.path() and url.fragment():
            self.show_topic(self.current_doc, url.fragment())
        elif url.scheme() in ("", "file"):
            # a link to a file in the repository that is not a help document: open on GitHub
            QDesktopServices.openUrl(
                QUrl("https://github.com/SamOne25/fiber-resonance-suite/blob/main/docs/" + path)
            )
