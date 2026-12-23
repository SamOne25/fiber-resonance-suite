"""Run slow work (instrument communication, file loading) outside the GUI thread.

The GUI thread only draws and reacts to input (see ``docs/architecture.md``). :func:`run_async`
runs a function in Qt's global thread pool and delivers the result or the exception back in
the GUI thread.
"""

from __future__ import annotations

import gc
import logging
import threading
import traceback
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal

__all__ = ["INSTRUMENT_LOCK", "GuiGarbageCollector", "pending_tasks", "run_async"]


log = logging.getLogger(__name__)


class _Signals(QObject):
    done = Signal(object)
    failed = Signal(object, str)


class _Task(QRunnable):
    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.fn = fn
        self.signals = _Signals()

    def run(self) -> None:
        try:
            result = self.fn()
        except Exception as exc:  # delivered to the GUI, never lost
            self.signals.failed.emit(exc, traceback.format_exc())
        else:
            self.signals.done.emit(result)


_RUNNING: set[_Task] = set()

INSTRUMENT_LOCK = threading.RLock()
"""Serialises instrument commands started from the GUI (see ``run_async(serial=True)``)."""


def _unless_deleted(callback: Callable[..., None]) -> Callable[..., None]:
    """Ignore a result that arrives after its window was closed and deleted."""

    def call(*args: Any) -> None:
        try:
            callback(*args)
        except RuntimeError as exc:
            if "deleted" not in str(exc):  # texts of PySide6 for deleted widgets and signals
                raise
            log.warning("Result after the window was closed: %s", args[0])

    return call


def run_async(
    fn: Callable[[], Any],
    on_done: Callable[[Any], None] | None = None,
    on_error: Callable[[BaseException, str], None] | None = None,
    *,
    serial: bool = False,
) -> None:
    """Run ``fn`` in a worker thread; the callbacks are called in the GUI thread.

    Args:
        fn: Function without arguments.
        on_done: Called with the result.
        on_error: Called with the exception and its traceback text.
        serial: Run one after another with all other ``serial`` tasks. Use it for instrument
            commands: an instrument must never get two command sequences at the same time
            (e.g. a quick second frequency change while the first is still read back).
    """
    if serial:
        inner = fn

        def fn() -> Any:
            with INSTRUMENT_LOCK:
                return inner()

    task = _Task(fn)
    task.setAutoDelete(False)
    _RUNNING.add(task)

    def finish(*_: Any) -> None:
        _RUNNING.discard(task)

    if on_done is not None:
        task.signals.done.connect(_unless_deleted(on_done))
    if on_error is not None:
        task.signals.failed.connect(_unless_deleted(on_error))
    task.signals.done.connect(finish)
    task.signals.failed.connect(finish)
    QThreadPool.globalInstance().start(task)


def pending_tasks() -> int:
    """Number of tasks started with :func:`run_async` that have not finished yet."""
    return len(_RUNNING)


class GuiGarbageCollector(QObject):
    """Runs Python's cyclic garbage collection only in the GUI thread.

    Python collects in whatever thread happens to allocate. If a measurement thread collects a
    closed dialog, it deletes Qt objects outside the GUI thread; with a second deletion in the
    GUI thread both threads can wait for each other forever.
    """

    INTERVAL_MS = 1000

    def __init__(self, parent: QObject | None = None) -> None:
        """Switch the automatic collection off and start the timer."""
        super().__init__(parent)
        self._thresholds = gc.get_threshold()
        gc.disable()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self.check)
        self._timer.start(self.INTERVAL_MS)

    def check(self) -> None:
        """Collect the generations that are due (same limits as the automatic collection)."""
        counts = gc.get_count()
        for generation in (2, 1, 0):
            if counts[generation] > self._thresholds[generation] > 0:
                gc.collect(generation)
                return

    def stop(self) -> None:
        """Return to the automatic collection."""
        self._timer.stop()
        gc.enable()
