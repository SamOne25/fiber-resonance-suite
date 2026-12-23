"""Tooltips in two levels (Phase 1 section 4, decision B22).

* **Short tooltip** - always: one line that says what a control does.
* **Extended tooltip** - can be switched off (*Settings → Help* or *Help → Extended tooltips*):
  explains in detail what the program does - which commands go to which instrument and in
  which order, what happens to the data, the formula used, assumptions and limits.

All texts live in :mod:`frsuite.gui_common.tooltip_texts` (one place to review and, later,
to translate). A control gets its tooltip with :func:`set_tip`; the key is stored as a Qt
property. :class:`TooltipFilter`, installed once on the application, decides at the moment the
tooltip is shown whether the short or the extended version is used, so switching the level
needs no refresh of the widgets. Holding **Shift** while the tooltip appears shows the
extended text even when extended tooltips are off.

Widgets created without the filter (tests, dialogs before :func:`install_tooltips`) still have
the short text as normal Qt tooltip.
"""

from __future__ import annotations

import html
import re
from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtGui import QGuiApplication, QHelpEvent
from PySide6.QtWidgets import QApplication, QFormLayout, QToolTip, QWidget

from frsuite.gui_common.tooltip_texts import TIPS, Tip

__all__ = [
    "TIPS",
    "Tip",
    "TooltipFilter",
    "install_tooltips",
    "label_tips",
    "markup_to_html",
    "set_tip",
    "tooltip_html",
]

_KEY = "fbg_tip"
_EXTRA = "fbg_tip_extra"


def markup_to_html(text: str) -> str:
    """Convert the small markup of the tooltip texts to HTML.

    Paragraphs are separated by blank lines, lines starting with ``- `` become bullets (a
    following line without ``- `` continues the item), ``code`` is shown in a fixed font,
    ``**bold**`` in bold and ``*italic*`` in italics.
    """
    out: list[str] = []
    for block in re.split(r"\n\s*\n", text.strip()):
        lines = [ln.strip() for ln in block.strip().splitlines() if ln.strip()]
        if not lines:
            continue
        if lines[0].startswith("- "):
            items: list[str] = []
            for ln in lines:  # a line without "- " continues the previous item
                if ln.startswith("- ") or not items:
                    items.append(ln.removeprefix("- "))
                else:
                    items[-1] += " " + ln
            lis = "".join(f"<li>{_inline(it)}</li>" for it in items)
            out.append(f"<ul style='margin-top:0; margin-bottom:0'>{lis}</ul>")
        else:
            out.append(f"<p>{_inline(' '.join(lines))}</p>")
    return "".join(out)


def _inline(text: str) -> str:
    t = html.escape(text, quote=False)
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    return re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?![\w*])", r"<i>\1</i>", t)


def tooltip_html(key: str, extended: bool, extra: str = "") -> str:
    """Text of a tooltip.

    Args:
        key: Key in :data:`TIPS`.
        extended: Show the extended explanation as well.
        extra: Additional extended text known only at run time (e.g. the SCPI command of a
            profile action).

    Raises:
        KeyError: Unknown key.
    """
    tip = TIPS[key]
    if not extended or not (tip.extended or extra):
        return tip.short
    body = markup_to_html(tip.extended + ("\n\n" + extra if extra else ""))
    return f"<b>{html.escape(tip.short, quote=False)}</b><hr>{body}"


def set_tip(widget: QWidget, key: str, extra: str = "") -> None:
    """Give a widget the tooltip ``key`` (short text now, extended text by the filter).

    Raises:
        KeyError: Unknown key (caught by the tests, so every key used exists).
    """
    tip = TIPS[key]
    widget.setProperty(_KEY, key)
    widget.setProperty(_EXTRA, extra)
    widget.setToolTip(tip.short)


def label_tips(form: QFormLayout) -> None:
    """Give the labels of a form the tooltips of their fields."""
    for row in range(form.rowCount()):
        field = form.itemAt(row, QFormLayout.ItemRole.FieldRole)
        label = form.itemAt(row, QFormLayout.ItemRole.LabelRole)
        if field is None or label is None:
            continue
        fw, lw = field.widget(), label.widget()
        if fw is None or lw is None or not fw.property(_KEY):
            continue
        lw.setProperty(_KEY, fw.property(_KEY))
        lw.setProperty(_EXTRA, fw.property(_EXTRA))
        lw.setToolTip(fw.toolTip())


class TooltipFilter(QObject):
    """Shows short or extended tooltips for widgets that have a tooltip key."""

    def __init__(self, extended: Callable[[], bool], parent: QObject | None = None) -> None:
        """Create the filter; ``extended()`` tells whether extended tooltips are on."""
        super().__init__(parent)
        self.extended = extended

    def text_for(self, widget: QWidget, shift: bool = False) -> str | None:
        """Tooltip of a widget (``None`` if it has no tooltip key)."""
        key = widget.property(_KEY)
        if not key or str(key) not in TIPS:
            return None
        extra = widget.property(_EXTRA) or ""
        return tooltip_html(str(key), bool(self.extended()) or shift, str(extra))

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:  # noqa: N802 - Qt API
        """Replace the tooltip text when a tooltip is about to be shown."""
        if event.type() == QEvent.Type.ToolTip and isinstance(obj, QWidget):
            shift = bool(
                QGuiApplication.queryKeyboardModifiers() & Qt.KeyboardModifier.ShiftModifier
            )
            text = self.text_for(obj, shift)
            if text is not None and isinstance(event, QHelpEvent):
                if obj.toolTip() != TIPS[str(obj.property(_KEY))].short:
                    # the program replaced the text later (e.g. why a control is disabled)
                    return False
                QToolTip.showText(event.globalPos(), text, obj)
                return True
        return False


def install_tooltips(
    app: QApplication, extended: Callable[[], bool], owner: QObject | None = None
) -> TooltipFilter:
    """Install the tooltip filter on the application.

    Args:
        app: The application.
        extended: Tells whether extended tooltips are on.
        owner: Object that owns the filter (the main window); when it is deleted the filter
            is deleted and removed from the application too.
    """
    f = TooltipFilter(extended, owner if owner is not None else app)
    app.installEventFilter(f)
    return f
