"""Start the GUI application."""

from __future__ import annotations

import logging
import sys
import traceback
from collections.abc import Sequence
from pathlib import PureWindowsPath
from types import TracebackType

__all__ = ["run", "short_traceback"]

log = logging.getLogger(__name__)


def short_traceback(
    etype: type[BaseException], value: BaseException, tb: TracebackType | None
) -> str:
    """Traceback with file names only: the folders would show the user name in a report."""
    lines = [
        f"{PureWindowsPath(f.filename).name}:{f.lineno} {f.name}" for f in traceback.extract_tb(tb)
    ]
    return "\n".join([*lines[-12:], f"{etype.__name__}: {value}"])


def run(
    app_name: str | None = "suite",
    demo: bool = False,
    files: Sequence[str] = (),
    legacy: bool = False,
) -> int:
    """Start Fiber Resonance Suite and return the exit code.

    Args:
        app_name: ``suite``, ``measure`` or ``analyze``; ``None`` = the start dialog (or the
            choice saved in the settings). ``measure`` and ``analyze`` show only their part.
        demo: Start with simulated instruments.
        files: Measurement files to open.
        legacy: Also read old file formats (``--legacy``); otherwise they are refused.
    """
    try:
        from PySide6.QtWidgets import QApplication, QMessageBox
    except ImportError as exc:
        print(
            f"The GUI needs PySide6: pip install fiber-resonance-suite[gui]\n(import error: {exc})"
        )
        return 1

    from frsuite.apps.suite.main_window import MainWindow
    from frsuite.core.settings import Settings, adopt_old_config, config_dir
    from frsuite.gui_common.beta import ReportDialog
    from frsuite.gui_common.logs import setup_logging
    from frsuite.gui_common.worker import GuiGarbageCollector
    from frsuite.io import set_legacy_mode

    adopted = adopt_old_config()
    settings = Settings.load()
    log_file = setup_logging(
        config_dir() / "logs",
        float(settings.get("logging.max_file_mb")),
        int(settings.get("logging.backups")),
    )
    if adopted is not None:
        log.info("Settings copied from %s", adopted)
    app = QApplication.instance() or QApplication(sys.argv[:1])
    app.setApplicationName("Fiber Resonance Suite")
    app.setOrganizationName("Fiber Resonance Suite")

    def excepthook(
        etype: type[BaseException], value: BaseException, tb: TracebackType | None
    ) -> None:
        text = "".join(traceback.format_exception(etype, value, tb))
        log.critical("Unexpected error:\n%s", text)
        box = QMessageBox(
            QMessageBox.Icon.Critical,
            "Unexpected error",
            f"{etype.__name__}: {value}\n\nThe details are in the log file:\n{log_file}",
            QMessageBox.StandardButton.Close,
        )
        report = box.addButton("Report a problem ...", QMessageBox.ButtonRole.ActionRole)
        box.exec()
        if box.clickedButton() is report:
            # only the end of the traceback without the folders (they contain the user name)
            ReportDialog(error=short_traceback(etype, value, tb)).exec()

    sys.excepthook = excepthook
    if app_name is None:
        saved = str(settings.get("general.start_choice"))
        if saved != "ask":
            app_name = saved
        else:
            from frsuite.apps.suite.start_dialog import StartDialog

            dlg = StartDialog(settings, demo, legacy)
            if not dlg.exec() or dlg.choice is None:
                return 0
            app_name, demo, legacy = dlg.choice
    set_legacy_mode(legacy)
    window = MainWindow(settings, app_name, demo, only=app_name != "suite")
    if legacy:
        window.setWindowTitle(window.windowTitle() + " (legacy mode: old files)")
        window.statusBar().showMessage(window.statusBar().currentMessage() + "  |  legacy mode")
    window.show()
    if files:
        window.open_files(files)
    collector = GuiGarbageCollector(app)
    try:
        return int(app.exec())
    finally:
        collector.stop()
