"""Informational dialogs with "Don't show again" (decision B2).

Every informational dialog goes through :func:`show_hint`. It has a "Don't show again" checkbox
and tells the user where to switch it on again (Settings -> Hints). Safety prompts (e.g.
closing during a measurement) use :func:`ask_safety` and can never be disabled.
"""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtWidgets import QCheckBox, QMessageBox, QWidget

from frsuite.core.project import BETA_NOTICE
from frsuite.core.settings import Settings

__all__ = ["HINTS", "ask_safety", "show_hint"]

HINTS: dict[str, tuple[str, str]] = {
    "startup.beta": ("Fiber Resonance Suite is still in development", BETA_NOTICE),
    "startup.units": (
        "Check the instrument units",
        "Please check in which units your instruments expect and return values (e.g. "
        "pulse width in s or ns, wavelength in nm or m). The units of every instrument action "
        "are shown and can be changed under Tools → Instruments.",
    ),
    "export.raw_vs_results": (
        "Raw data or results",
        "'Export raw data' writes the measured curves themselves (wavelength, dBm, mW and "
        "the scope traces). 'Export results' writes the calculated values (peak, width, "
        "power ...). Both use a semicolon as separator and, by default, a decimal comma.",
    ),
}
"""Known hints: id -> (title, text)."""

_REENABLE = "Can be re-enabled under Settings → Hints."


def show_hint(
    parent: QWidget | None,
    settings: Settings,
    hint_id: str,
    *,
    extra_button: tuple[str, Callable[[], None]] | None = None,
    title: str | None = None,
    text: str | None = None,
) -> bool:
    """Show an informational hint unless the user disabled it.

    Args:
        parent: Parent widget.
        settings: Settings holding the disabled hints.
        hint_id: Id of the hint (see :data:`HINTS`).
        extra_button: Optional (text, callback), e.g. a button to the instrument settings.
        title: Override of the title.
        text: Override of the text.

    Returns:
        True if the hint was shown.
    """
    if settings.hint_hidden(hint_id):
        return False
    default_title, default_text = HINTS.get(hint_id, (hint_id, ""))
    title = title or default_title
    box = QMessageBox(parent)
    box.setIcon(QMessageBox.Icon.Information)
    box.setWindowTitle(title)
    box.setText(text or default_text)
    box.setInformativeText(_REENABLE)
    check = QCheckBox("Don't show again")
    box.setCheckBox(check)
    extra = None
    if extra_button is not None:
        extra = box.addButton(extra_button[0], QMessageBox.ButtonRole.ActionRole)
    box.addButton(QMessageBox.StandardButton.Ok)
    box.exec()
    if check.isChecked():
        settings.hide_hint(hint_id, title)
        settings.save()
    if extra is not None and box.clickedButton() is extra and extra_button is not None:
        extra_button[1]()
    return True


def ask_safety(parent: QWidget | None, title: str, text: str) -> bool:
    """Safety question (cannot be disabled). Returns True for "Yes"."""
    answer = QMessageBox.warning(
        parent,
        title,
        text,
        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        QMessageBox.StandardButton.No,
    )
    return answer == QMessageBox.StandardButton.Yes
