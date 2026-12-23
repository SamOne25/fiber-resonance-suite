"""Events sent by the engine and the interface for questions to the user.

The engine runs in a worker thread and never touches the GUI. It reports everything through
an event callback (the GUI forwards the events to its main thread) and asks the user through
an :class:`Interaction` object (the GUI shows dialogs and blocks the worker until answered).
"""

from __future__ import annotations

import enum
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

import numpy as np
import numpy.typing as npt

from frsuite.core.model import MeasurementState, SweepRecord

__all__ = [
    "AutoInteraction",
    "EngineState",
    "ErrorDecision",
    "Event",
    "EventSink",
    "Finished",
    "Interaction",
    "LogMessage",
    "Progress",
    "StateChanged",
    "StepFailure",
    "SweepAcquired",
]

FloatArray = npt.NDArray[np.float64]


class EngineState(enum.StrEnum):
    """State of the engine."""

    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPING = "stopping"
    FINISHED = "finished"


class ErrorDecision(enum.StrEnum):
    """Answer to a failed step (decision B11)."""

    RETRY = "retry"
    SKIP = "skip"
    SKIP_ALWAYS = "skip_always"
    """Skip this and all further failing steps without asking."""
    ABORT = "abort"
    """Stop and save what was measured."""


@dataclass
class StepFailure:
    """Description of a failed step shown in the pause dialog."""

    step_index: int
    step_label: str | None
    instrument: str
    action: str | None
    command: str | None
    message: str
    kind: str
    attempt: int


class Event:
    """Base class of all events."""


@dataclass
class StateChanged(Event):
    """The engine state changed."""

    state: EngineState
    reason: str | None = None


@dataclass
class Progress(Event):
    """Progress after every step."""

    done: int
    planned: int | None
    step_label: str | None
    elapsed_s: float
    remaining_s: float | None


@dataclass
class SweepAcquired(Event):
    """A sweep was measured (live plots, live analysis)."""

    record: SweepRecord
    spectrum: FloatArray | None
    scope: FloatArray | None
    saved: bool


@dataclass
class LogMessage(Event):
    """Entry for the event log.

    Levels: ``info``, ``warning``, ``error``; ``notice`` (information) and ``attention``
    (warning) are also shown to the user at once.
    """

    level: str
    source: str
    message: str


@dataclass
class Finished(Event):
    """The measurement ended."""

    state: MeasurementState
    path: Path | None
    reason: str | None = None
    sweeps: int = 0
    skipped: list[int] = field(default_factory=list)


EventSink = Callable[[Event], None]


class Interaction(Protocol):
    """Questions the engine asks the user. All calls come from the worker thread."""

    def set_manual(self, key: str, label: str, value: float, unit: str) -> bool:
        """Ask the user to set a manual parameter to ``value``; ``False`` = abort."""

    def ask_manual_changed(
        self, key: str, label: str, previous: float | None, unit: str
    ) -> float | None:
        """Ask "Has it changed?"; return the new value or ``None`` to keep the previous one."""

    def on_error(self, failure: StepFailure) -> ErrorDecision:
        """A step failed: retry, skip or abort (the GUI may open the SCPI console first)."""

    def continue_after_round(self, round_index: int) -> bool:
        """Hop with "ask after every round": continue? ``False`` = stop (and save)."""

    def save_on_stop(self, sweeps: int) -> bool:
        """The user stopped the measurement: save what was measured?"""

    # Optional, looked up with getattr so that older interactions keep working:
    # ``edit_notes(notes, tags, sweeps) -> tuple[str, list[str]] | None`` is the note dialog
    # before saving (decision D6); ``None`` keeps notes and tags unchanged.


class AutoInteraction:
    """Answers without a user (command line, scripts, tests).

    Args:
        manual_values: Answers for "has it changed?" by key (default: keep previous).
        on_error_decision: Answer to failed steps (default: abort and save).
        rounds_to_continue: Number of rounds answered with "continue" (``None`` = always).
        save: Answer to "save on stop?".
    """

    def __init__(
        self,
        manual_values: dict[str, list[float | None]] | None = None,
        on_error_decision: ErrorDecision | list[ErrorDecision] = ErrorDecision.ABORT,
        rounds_to_continue: int | None = None,
        save: bool = True,
    ) -> None:
        """Create the interaction with fixed answers."""
        self.manual_values = {k: list(v) for k, v in (manual_values or {}).items()}
        self.decisions = list(on_error_decision) if isinstance(on_error_decision, list) else None
        self.default_decision = (
            on_error_decision
            if isinstance(on_error_decision, ErrorDecision)
            else ErrorDecision.ABORT
        )
        self.rounds_to_continue = rounds_to_continue
        self.save = save
        self.asked: list[str] = []
        self.failures: list[StepFailure] = []

    def set_manual(self, key: str, label: str, value: float, unit: str) -> bool:
        """Accept every requested value."""
        self.asked.append(f"set {key}={value:g} {unit}".rstrip())
        return True

    def ask_manual_changed(
        self, key: str, label: str, previous: float | None, unit: str
    ) -> float | None:
        """Return the next scripted value (default: keep previous)."""
        self.asked.append(f"changed {key}?")
        values = self.manual_values.get(key)
        return values.pop(0) if values else None

    def on_error(self, failure: StepFailure) -> ErrorDecision:
        """Return the scripted decision."""
        self.failures.append(failure)
        if self.decisions:
            return self.decisions.pop(0)
        return self.default_decision

    def continue_after_round(self, round_index: int) -> bool:
        """Continue for the configured number of rounds."""
        self.asked.append(f"round {round_index}")
        return self.rounds_to_continue is None or round_index + 1 < self.rounds_to_continue

    def save_on_stop(self, sweeps: int) -> bool:
        """Return the configured answer."""
        self.asked.append("save?")
        return self.save
