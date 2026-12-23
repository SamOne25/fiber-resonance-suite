"""Connect the measurement engine (worker thread) with the GUI thread.

* :class:`EventBridge` turns engine events into a Qt signal; Qt delivers it in the GUI thread.
* :class:`GuiInteraction` implements the engine's questions (manual values, failed commands,
  "continue?", "save?", notes). The worker thread sends the question to the GUI thread and
  blocks until the user answered (see ``docs/architecture.md``, threading model).

The actual dialogs live in an *asker* object (any object with the methods of
:class:`~frsuite.acquisition.events.Interaction` plus ``edit_notes``), so tests can answer
without dialogs.
"""

from __future__ import annotations

import logging
import threading
from collections import deque
from dataclasses import dataclass, field
from typing import Any

from PySide6.QtCore import QObject, QThread, QTimer, Signal, Slot

from frsuite.acquisition.events import ErrorDecision, Event, StepFailure

__all__ = ["EventBridge", "GuiInteraction"]

log = logging.getLogger(__name__)


class EventBridge(QObject):
    """Callable passed to the engine as ``on_event``; re-emits every event as a signal.

    The GUI thread takes one event per pass of its event loop, so clicks and timers are handled
    even if sweeps arrive faster than they can be drawn. If more than :attr:`MAX_WAITING` events
    are waiting, the worker thread pauses briefly until the GUI has caught up.
    """

    MAX_WAITING = 8
    PAUSE_S = 0.5
    """Longest pause per event; a blocked GUI never stops a measurement."""

    received = Signal(object)
    _arrived = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        """Create the bridge in the GUI thread."""
        super().__init__(parent)
        self._events: deque[Event] = deque()
        self._changed = threading.Condition()
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self._next)
        self._arrived.connect(self._timer.start)
        self.closing = False
        """Set when the window closes: the GUI thread waits for the worker, so no pauses."""

    def __call__(self, ev: Event) -> None:
        """Called from the worker thread."""
        with self._changed:
            self._events.append(ev)
        self._arrived.emit()
        if QThread.currentThread() is not self.thread():
            with self._changed:
                self._changed.wait_for(
                    lambda: self.closing or len(self._events) <= self.MAX_WAITING, self.PAUSE_S
                )

    def _next(self) -> None:
        with self._changed:
            if not self._events:
                return
            ev = self._events.popleft()
            if self._events:  # before the event: its handler may open a dialog
                self._timer.start()
            self._changed.notify_all()
        self.received.emit(ev)

    def flush(self) -> None:
        """Deliver all waiting events now (GUI thread)."""
        while self._events:
            self._next()


@dataclass
class _Request:
    name: str
    args: tuple[Any, ...]
    default: Any
    done: threading.Event = field(default_factory=threading.Event)
    result: Any = None


# answers used when the window closes while the worker waits for an answer
_CANCEL_ANSWERS: dict[str, Any] = {
    "set_manual": False,
    "ask_manual_changed": None,
    "on_error": ErrorDecision.ABORT,
    "continue_after_round": False,
    "save_on_stop": True,
    "edit_notes": None,
}


class GuiInteraction(QObject):
    """Questions of the engine, answered in the GUI thread by ``asker``.

    Args:
        asker: Object with the methods ``set_manual``, ``ask_manual_changed``, ``on_error``,
            ``continue_after_round``, ``save_on_stop`` and ``edit_notes``; they are called in
            the GUI thread.
        bridge: Its waiting events are delivered before a question is asked.
    """

    _request = Signal(object)

    def __init__(
        self, asker: Any, parent: QObject | None = None, bridge: EventBridge | None = None
    ) -> None:
        """Create the interaction."""
        super().__init__(parent)
        self.asker = asker
        self.bridge = bridge
        self._pending: list[_Request] = []
        self._lock = threading.Lock()
        self.closing = False
        """Set when the window closes: questions get the safe default answer at once."""
        self._request.connect(self._handle)

    # ------------------------------------------------------------------ plumbing
    def _call(self, name: str, *args: Any) -> Any:
        default = _CANCEL_ANSWERS[name]
        if self.closing:
            return default
        if QThread.currentThread() is self.thread():
            return getattr(self.asker, name)(*args)
        req = _Request(name, args, default)
        with self._lock:
            self._pending.append(req)
        self._request.emit(req)
        req.done.wait()
        return req.result

    @Slot(object)
    def _handle(self, req: _Request) -> None:
        try:
            if self.bridge is not None:
                self.bridge.flush()
            if not req.done.is_set():
                req.result = getattr(self.asker, req.name)(*req.args)
        except Exception:  # a broken dialog must not block the worker forever
            log.exception("question %s failed", req.name)
            req.result = req.default
        finally:
            with self._lock:
                if req in self._pending:
                    self._pending.remove(req)
            req.done.set()

    def cancel_pending(self) -> None:
        """Answer all open questions with safe defaults (window closes)."""
        with self._lock:
            pending, self._pending = self._pending, []
        for req in pending:
            if not req.done.is_set():
                req.result = req.default
                req.done.set()

    # ------------------------------------------------------------------ Interaction
    def set_manual(self, key: str, label: str, value: float, unit: str) -> bool:
        """Ask the user to set a manual parameter."""
        return bool(self._call("set_manual", key, label, value, unit))

    def ask_manual_changed(
        self, key: str, label: str, previous: float | None, unit: str
    ) -> float | None:
        """Ask whether a manual parameter changed."""
        answer = self._call("ask_manual_changed", key, label, previous, unit)
        return None if answer is None else float(answer)

    def on_error(self, failure: StepFailure) -> ErrorDecision:
        """A step failed (decision B11)."""
        return ErrorDecision(self._call("on_error", failure))

    def continue_after_round(self, round_index: int) -> bool:
        """Hop: continue after this round?"""
        return bool(self._call("continue_after_round", round_index))

    def save_on_stop(self, sweeps: int) -> bool:
        """Save what was measured after a stop?"""
        return bool(self._call("save_on_stop", sweeps))

    def edit_notes(self, notes: str, tags: list[str], sweeps: int) -> tuple[str, list[str]] | None:
        """Note dialog before saving (decision D6)."""
        answer = self._call("edit_notes", notes, tags, sweeps)
        if answer is None:
            return None
        text, new_tags = answer
        return str(text), [str(t) for t in new_tags]
