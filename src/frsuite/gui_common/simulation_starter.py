"""Starts the separate pulse simulation (package ``pulssim``), if the user has it.

The simulation is a program of its own and not part of this one. It runs as a separate process
with its own Python environment, so neither program can disturb the other. The settings
``simulation.folder`` and ``simulation.environment`` say where it is.
"""

from __future__ import annotations

import logging
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal

__all__ = ["PACKAGE", "SimulationStarter", "find_python", "start_environment"]

log = logging.getLogger(__name__)

PACKAGE = "pulssim"
WATCH_MS = 500
WATCH_COUNT = 40
"""The start is watched for 20 s; after that the program is regarded as running."""


def find_python(environment: str) -> Path | None:
    """Python program of an environment (its folder or the program itself).

    An empty text means the Python this program runs with. ``None`` if there is none.
    """
    text = environment.strip()
    if not text:
        return Path(sys.executable)
    path = Path(text)
    if path.is_file():
        return path
    names = ("python.exe", "Scripts/python.exe", "bin/python")
    return next((path / n for n in names if (path / n).is_file()), None)


def start_environment(python: Path) -> dict[str, str]:
    """Environment variables for another Python, without the ones of this program."""
    own = ("PYTHON", "QT_PLUGIN_PATH", "QT_QPA_PLATFORM_PLUGIN_PATH", "QML", "CONDA_", "VIRTUAL_")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(own)}
    root = python.parent
    folders = [root, root / "Library" / "bin", root / "Scripts"]  # conda on Windows
    before = [str(f) for f in folders if f.is_dir()]
    env["PATH"] = os.pathsep.join([*before, env.get("PATH", "")])
    return env


class SimulationStarter(QObject):
    """Starts the simulation once and reports if it ends with an error.

    Args:
        log_file: File for the messages of the simulation.
        parent: Parent object.
    """

    failed = Signal(str)

    def __init__(self, log_file: Path, parent: QObject | None = None) -> None:
        """Create the starter; nothing is started yet."""
        super().__init__(parent)
        self.log_file = log_file
        self.process: subprocess.Popen[bytes] | None = None
        self._left = 0
        self._timer = QTimer(self)
        self._timer.setInterval(WATCH_MS)
        self._timer.timeout.connect(self._watch)

    @property
    def running(self) -> bool:
        """Whether the simulation started here is still open."""
        return self.process is not None and self.process.poll() is None

    def start(self, folder: str, environment: str) -> bool:
        """Start the simulation; returns False if it cannot be started."""
        place = Path(folder.strip())
        if not (place / PACKAGE / "__main__.py").is_file():
            self.failed.emit(f"No pulse simulation in {place} (no folder '{PACKAGE}').")
            return False
        python = find_python(environment)
        if python is None:
            self.failed.emit(f"No Python in the environment {environment.strip()}.")
            return False
        try:
            self.log_file.parent.mkdir(parents=True, exist_ok=True)
            with self.log_file.open("wb") as out:
                self.process = subprocess.Popen(
                    [str(python), "-m", PACKAGE],
                    cwd=place,
                    env=start_environment(python),
                    stdin=subprocess.DEVNULL,
                    stdout=out,
                    stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        except OSError as exc:
            self.failed.emit(f"The pulse simulation cannot be started: {exc}")
            return False
        log.info("Pulse simulation started from %s with %s", place, python)
        self._left = WATCH_COUNT
        self._timer.start()
        return True

    def _watch(self) -> None:
        """Report an error that ends the simulation right after its start."""
        self._left -= 1
        code = self.process.poll() if self.process is not None else 0
        if code is None and self._left > 0:
            return
        self._timer.stop()
        if code:
            self.failed.emit(f"The pulse simulation stopped: {self._last_line()}")

    def _last_line(self) -> str:
        try:
            lines = self.log_file.read_text(encoding="utf-8", errors="replace").split("\n")
        except OSError:
            lines = []
        return next((x.strip() for x in reversed(lines) if x.strip()), "no message")
