"""Sequences: several measurements, waiting times and settings one after another.

A :class:`Sequence` is pure data: a list of blocks that is repeated for a number of rounds.

* :class:`MeasureBlock` - a measurement plan (any mode except live and endless hops); every
  repetition is saved as its own file, exactly like a measurement started by hand.
* :class:`SettingsBlock` - send instrument settings, e.g. generator output off at the end.
* :class:`WaitBlock` - wait a duration; :class:`WaitUntilBlock` - wait until a time of day.

:class:`SequenceRunner` executes it in a worker thread with one
:class:`~frsuite.acquisition.engine.Engine` per measurement. It offers the same control methods
as the engine (``start``, ``pause``, ``resume``, ``stop``, ``wait``).

Errors: normally the user is asked like in a single measurement, and *abort* ends the sequence.
With ``unattended`` nobody is asked (:class:`UnattendedInteraction`): a failing step is retried
twice and then skipped, several failing steps in a row end the measurement (what was measured
is saved), and two failed measurements in a row end the sequence. If a settings block fails, the
sequence always ends, because everything after it would be measured with wrong settings.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from frsuite.acquisition.engine import Engine, EngineConfig, InstrumentSet
from frsuite.acquisition.events import (
    AutoInteraction,
    EngineState,
    ErrorDecision,
    Event,
    EventSink,
    Finished,
    Interaction,
    LogMessage,
    StateChanged,
    StepFailure,
)
from frsuite.acquisition.plan import ParameterScanPlan, Plan, PlanError, plan_from_dict
from frsuite.core.model import MeasurementState
from frsuite.instruments.instrument import InstrumentError
from frsuite.instruments.procedures import apply_settings
from frsuite.instruments.transport import TransportError

__all__ = [
    "Block",
    "BlockStarted",
    "MeasureBlock",
    "Sequence",
    "SequenceFinished",
    "SequenceRunner",
    "SequenceWaiting",
    "SettingsBlock",
    "UnattendedInteraction",
    "WaitBlock",
    "WaitUntilBlock",
]

log = logging.getLogger(__name__)

SEQUENCE_VERSION = 1
RETRIES = 2
MAX_FAILED_STEPS = 5
MAX_FAILED_BLOCKS = 2


# --------------------------------------------------------------------------- data
@dataclass
class MeasureBlock:
    """One measurement.

    Attributes:
        plan: What is measured.
        label: Name; stored as note of the measurement.
        repeats: How often it is measured (one file each).
        inputs: Inputs of the GUI the plan was made from (to edit it again); not interpreted.
    """

    plan: Plan
    label: str = ""
    repeats: int = 1
    inputs: dict[str, Any] = field(default_factory=dict)

    def problems(self) -> list[str]:
        """Everything that prevents running the block."""
        out = self.plan.validate()
        if not self.plan.saves:
            out.append("live mode cannot be part of a sequence")
        elif not out and self.plan.planned_steps is None:
            out.append("an endless measurement cannot be part of a sequence")
        if self.repeats < 1:
            out.append("at least one repetition is needed")
        return out

    def to_dict(self) -> dict[str, Any]:
        """Block as stored in a sequence file."""
        return {
            "type": "measure",
            "label": self.label,
            "repeats": self.repeats,
            "plan": self.plan.to_dict(),
            "inputs": self.inputs,
        }


@dataclass
class SettingsBlock:
    """Send instrument settings (role → key → value, like in a plan)."""

    settings: dict[str, dict[str, Any]] = field(default_factory=dict)
    label: str = ""

    def problems(self) -> list[str]:
        """Everything that prevents running the block."""
        return [] if any(self.settings.values()) else ["there is nothing to send"]

    def to_dict(self) -> dict[str, Any]:
        """Block as stored in a sequence file."""
        return {"type": "settings", "label": self.label, "settings": self.settings}


@dataclass
class WaitBlock:
    """Wait for a duration."""

    seconds: float = 60.0
    label: str = ""

    def problems(self) -> list[str]:
        """Everything that prevents running the block."""
        return [] if self.seconds >= 0 else ["the waiting time must not be negative"]

    def to_dict(self) -> dict[str, Any]:
        """Block as stored in a sequence file."""
        return {"type": "wait", "label": self.label, "seconds": self.seconds}


@dataclass
class WaitUntilBlock:
    """Wait until a time of day (local time; the next day if it is already over)."""

    hour: int = 0
    minute: int = 0
    label: str = ""

    def problems(self) -> list[str]:
        """Everything that prevents running the block."""
        ok = 0 <= self.hour < 24 and 0 <= self.minute < 60
        return [] if ok else ["the time of day is not valid"]

    def seconds_from(self, now: datetime) -> float:
        """Waiting time from ``now``."""
        target = now.replace(hour=self.hour, minute=self.minute, second=0, microsecond=0)
        if target <= now:
            target += timedelta(days=1)
        return (target - now).total_seconds()

    def to_dict(self) -> dict[str, Any]:
        """Block as stored in a sequence file."""
        return {
            "type": "wait_until",
            "label": self.label,
            "time": f"{self.hour:02d}:{self.minute:02d}",
        }


Block = MeasureBlock | SettingsBlock | WaitBlock | WaitUntilBlock


def _block_from_dict(data: Mapping[str, Any]) -> Block:
    kind = data.get("type")
    label = str(data.get("label", ""))
    if kind == "measure":
        inputs = data.get("inputs")
        return MeasureBlock(
            plan_from_dict(data["plan"]),
            label,
            int(data.get("repeats", 1)),
            dict(inputs) if isinstance(inputs, Mapping) else {},
        )
    if kind == "settings":
        return SettingsBlock({r: dict(v) for r, v in data["settings"].items()}, label)
    if kind == "wait":
        return WaitBlock(float(data["seconds"]), label)
    if kind == "wait_until":
        hour, _, minute = str(data["time"]).partition(":")
        return WaitUntilBlock(int(hour), int(minute), label)
    raise ValueError(f"unknown block type {kind!r}")


@dataclass
class Sequence:
    """A list of blocks, repeated ``rounds`` times."""

    name: str = ""
    blocks: list[Block] = field(default_factory=list)
    rounds: int = 1
    unattended: bool = False

    def validate(self) -> list[str]:
        """All problems with the number of the block (empty list = valid)."""
        out = [] if self.blocks else ["the sequence is empty"]
        if self.rounds < 1:
            out.append("at least one round is needed")
        for i, block in enumerate(self.blocks, start=1):
            out += [f"block {i}: {p}" for p in block.problems()]
            if self.unattended and _asks_user(block):
                out.append(f"block {i}: manual parameters need somebody at the setup")
        return out

    def check(self) -> None:
        """Raise :class:`PlanError` if the sequence is invalid."""
        problems = self.validate()
        if problems:
            raise PlanError(problems)

    def estimate_s(self, sweep_s: float, now: datetime | None = None) -> float:
        """Rough duration for a given time per sweep (coarse pass only for adaptive scans)."""
        start = now or datetime.now()
        total = 0.0
        for _ in range(self.rounds):
            for block in self.blocks:
                if isinstance(block, MeasureBlock):
                    total += block.repeats * (block.plan.estimate_s(sweep_s) or 0.0)
                elif isinstance(block, WaitBlock):
                    total += block.seconds
                elif isinstance(block, WaitUntilBlock):
                    total += block.seconds_from(start + timedelta(seconds=total))
        return total

    def to_dict(self) -> dict[str, Any]:
        """Content of a sequence file."""
        return {
            "schema": "frsuite.sequence",
            "version": SEQUENCE_VERSION,
            "name": self.name,
            "rounds": self.rounds,
            "unattended": self.unattended,
            "blocks": [b.to_dict() for b in self.blocks],
        }

    @classmethod
    def from_dict(cls, data: Any) -> Sequence:
        """Read :meth:`to_dict`.

        Raises:
            ValueError: Not a sequence or damaged (also :class:`PlanError`).
        """
        if not isinstance(data, Mapping) or data.get("schema") not in (
            "frsuite.sequence",
            "fbgsuite.sequence",  # former FBG Suite
        ):
            raise ValueError("this is not a sequence file")
        if int(data.get("version", 1)) > SEQUENCE_VERSION:
            raise ValueError("the sequence was saved by a newer version of Fiber Resonance Suite")
        blocks: list[Block] = []
        for i, entry in enumerate(data.get("blocks") or [], start=1):
            try:
                blocks.append(_block_from_dict(entry))
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise ValueError(f"block {i} cannot be read: {exc}") from exc
        return cls(
            str(data.get("name", "")),
            blocks,
            int(data.get("rounds", 1)),
            bool(data.get("unattended", False)),
        )


def _asks_user(block: Block) -> bool:
    if not isinstance(block, MeasureBlock):
        return False
    plan = block.plan
    return bool(getattr(plan, "ask_after_round", False)) or (
        isinstance(plan, ParameterScanPlan) and any(c.startswith("manual.") for c in plan.columns)
    )


# --------------------------------------------------------------------------- events
@dataclass
class BlockStarted(Event):
    """A block begins (``plan`` is set for measurements)."""

    index: int
    block: Block
    round: int
    rounds: int
    repeat: int = 0
    plan: Plan | None = None


@dataclass
class SequenceWaiting(Event):
    """Remaining time of a waiting block (about once per second)."""

    index: int
    remaining_s: float


@dataclass
class SequenceFinished(Finished):
    """The sequence ended; ``path`` is the last file, ``files`` are all files."""

    files: list[Path] = field(default_factory=list)
    failed_blocks: int = 0


# --------------------------------------------------------------------------- questions
class _SequenceInteraction:
    """Passes the questions on; there is no note dialog between the measurements."""

    def __init__(self, base: Interaction) -> None:
        self.base = base

    def set_manual(self, key: str, label: str, value: float, unit: str) -> bool:
        """Ask the user."""
        return self.base.set_manual(key, label, value, unit)

    def ask_manual_changed(
        self, key: str, label: str, previous: float | None, unit: str
    ) -> float | None:
        """Ask the user."""
        return self.base.ask_manual_changed(key, label, previous, unit)

    def on_error(self, failure: StepFailure) -> ErrorDecision:
        """Ask the user."""
        return self.base.on_error(failure)

    def continue_after_round(self, round_index: int) -> bool:
        """Ask the user."""
        return self.base.continue_after_round(round_index)

    def save_on_stop(self, sweeps: int) -> bool:
        """Ask the user (who has just pressed Stop)."""
        return self.base.save_on_stop(sweeps)


class UnattendedInteraction(_SequenceInteraction):
    """Decides failed steps without asking: retry, skip, or end the measurement.

    Args:
        base: Used for the question after Stop.
        pause: Waits before a retry (interruptible by Stop).
    """

    def __init__(self, base: Interaction, pause: Callable[[], object] = lambda: None) -> None:
        """Create the interaction."""
        super().__init__(base)
        self._pause = pause
        self._last_failed = -1
        self._in_a_row = 0

    def on_error(self, failure: StepFailure) -> ErrorDecision:
        """Retry twice, then skip; several failed steps in a row end the measurement."""
        if failure.attempt <= RETRIES:
            self._pause()
            return ErrorDecision.RETRY
        consecutive = failure.step_index == self._last_failed + 1
        self._in_a_row = self._in_a_row + 1 if consecutive else 1
        self._last_failed = failure.step_index
        if self._in_a_row >= MAX_FAILED_STEPS:
            return ErrorDecision.ABORT
        return ErrorDecision.SKIP


# --------------------------------------------------------------------------- runner
class _EndError(Exception):
    def __init__(self, state: MeasurementState, reason: str) -> None:
        super().__init__(reason)
        self.state = state
        self.reason = reason


class SequenceRunner:
    """Executes a :class:`Sequence` (same control methods as the engine).

    Args:
        instruments: Connected instruments.
        config: Engine settings for all measurements.
        interaction: Answers questions.
        on_event: Receives the events of all measurements plus :class:`BlockStarted`,
            :class:`SequenceWaiting` and one :class:`SequenceFinished` at the end (the
            ``Finished`` events of the single measurements are not passed on).
        retry_pause_s: Waiting time before a retry in unattended sequences.
    """

    def __init__(
        self,
        instruments: InstrumentSet,
        config: EngineConfig | None = None,
        *,
        interaction: Interaction | None = None,
        on_event: EventSink | None = None,
        retry_pause_s: float = 5.0,
    ) -> None:
        """Create the runner."""
        self.instruments = instruments
        self.config = config or EngineConfig()
        self.interaction: Interaction = interaction or AutoInteraction()
        self._on_event = on_event
        self.retry_pause_s = retry_pause_s
        self._state = EngineState.IDLE
        self._stop = threading.Event()
        self._pause = threading.Event()
        self._wake = threading.Event()
        self._engine: Engine | None = None
        self._thread: threading.Thread | None = None
        self.result: SequenceFinished | None = None
        self.files: list[Path] = []
        self._sweeps = 0

    # ------------------------------------------------------------------ control
    @property
    def state(self) -> EngineState:
        """Current state."""
        return self._state

    def start(self, sequence: Sequence, first: int = 0) -> threading.Thread:
        """Run in a worker thread (see :meth:`run`)."""
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("a sequence is already running")
        self._thread = threading.Thread(
            target=self.run, args=(sequence, first), name="frsuite-sequence", daemon=True
        )
        self._thread.start()
        return self._thread

    def wait(self, timeout: float | None = None) -> SequenceFinished | None:
        """Wait for the worker thread; ``None`` while still running."""
        if self._thread is not None:
            self._thread.join(timeout)
        return self.result

    def pause(self) -> None:
        """Pause after the current sweep (waiting blocks at once)."""
        if self._state is EngineState.RUNNING:
            self._pause.set()
            self._wake.set()
            if self._engine is not None:
                self._engine.pause()

    def resume(self) -> None:
        """Continue."""
        self._pause.clear()
        self._wake.set()
        if self._engine is not None:
            self._engine.resume()

    def stop(self) -> None:
        """End the sequence after the current sweep."""
        self._stop.set()
        self._pause.clear()
        self._wake.set()
        if self._engine is not None:
            self._engine.stop()

    # ------------------------------------------------------------------ helpers
    def _emit(self, event: Event) -> None:
        if self._on_event is not None:
            try:
                self._on_event(event)
            except Exception:  # an error in the GUI must not end the sequence
                log.exception("event handler failed")

    def _set_state(self, state: EngineState, reason: str | None = None) -> None:
        self._state = state
        self._emit(StateChanged(state, reason))

    def _forward(self, event: Event) -> None:
        """Events of the current engine."""
        if isinstance(event, Finished):
            return
        if isinstance(event, StateChanged):
            if event.state is EngineState.FINISHED:
                return
            self._state = event.state
            if event.state is EngineState.RUNNING and self._engine is not None:
                # Stop or Pause pressed while the engine was starting (it clears both flags)
                if self._stop.is_set():
                    self._engine.stop()
                elif self._pause.is_set():
                    self._engine.pause()
        self._emit(event)

    def _sleep(self, seconds: float, index: int | None = None) -> None:
        """Wait; Stop ends it, Pause holds it (the time keeps running)."""
        end = datetime.now() + timedelta(seconds=max(0.0, seconds))
        paused = False
        while not self._stop.is_set():
            if self._pause.is_set():
                if not paused:
                    paused = True
                    self._set_state(EngineState.PAUSED, "paused by the user")
            else:
                if paused:
                    paused = False
                    self._set_state(EngineState.RUNNING)
                remaining = (end - datetime.now()).total_seconds()
                if remaining <= 0:
                    return
                if index is not None:
                    self._emit(SequenceWaiting(index, remaining))
            self._wake.wait(0.25 if paused else min(1.0, max(0.0, remaining)))
            self._wake.clear()

    def _check_stop(self) -> None:
        if self._pause.is_set():
            self._sleep(0.0)
        if self._stop.is_set():
            raise _EndError(MeasurementState.ABORTED, "stopped by the user")

    # ------------------------------------------------------------------ run
    def run(self, sequence: Sequence, first: int = 0) -> SequenceFinished:
        """Execute a sequence (blocking).

        Args:
            sequence: The sequence.
            first: Block to begin with in the first round (0-based).
        """
        sequence.check()
        self._stop.clear()
        self._pause.clear()
        self.result = None
        self.files = []
        self._sweeps = 0
        failed_blocks = 0
        failed_in_a_row = 0
        state, reason = MeasurementState.COMPLETE, None
        self._set_state(EngineState.RUNNING)
        try:
            for rnd in range(sequence.rounds):
                for index, block in enumerate(sequence.blocks):
                    if rnd == 0 and index < first:
                        continue
                    repeats = block.repeats if isinstance(block, MeasureBlock) else 1
                    for rep in range(repeats):
                        self._check_stop()
                        plan = block.plan if isinstance(block, MeasureBlock) else None
                        self._emit(BlockStarted(index, block, rnd, sequence.rounds, rep, plan))
                        if isinstance(block, MeasureBlock):
                            ok = self._measure(sequence, block, index)
                            failed_blocks += not ok
                            failed_in_a_row = 0 if ok else failed_in_a_row + 1
                            if failed_in_a_row >= MAX_FAILED_BLOCKS:
                                raise _EndError(
                                    MeasurementState.ABORTED,
                                    f"{failed_in_a_row} measurements in a row failed",
                                )
                        elif isinstance(block, SettingsBlock):
                            self._send(sequence, block, index)
                        else:
                            seconds = (
                                block.seconds
                                if isinstance(block, WaitBlock)
                                else block.seconds_from(datetime.now())
                            )
                            self._sleep(seconds, index)
            self._check_stop()
        except _EndError as end:
            state, reason = end.state, end.reason
        except Exception as exc:  # what was measured is already saved
            log.exception("sequence failed")
            state, reason = MeasurementState.FAILED, f"{type(exc).__name__}: {exc}"
        if state is not MeasurementState.COMPLETE:
            Engine(self.instruments, self.config, on_event=self._forward).safe_state(state)
        self.result = SequenceFinished(
            state,
            self.files[-1] if self.files else None,
            reason,
            self._sweeps,
            files=list(self.files),
            failed_blocks=failed_blocks,
        )
        self._set_state(EngineState.FINISHED, reason)
        self._emit(self.result)
        return self.result

    def _measure(self, sequence: Sequence, block: MeasureBlock, index: int) -> bool:
        """One measurement; returns False if it failed (unattended sequences go on)."""
        name = sequence.name.strip()
        config = replace(
            self.config,
            notes="\n".join(t for t in (self.config.notes, block.label) if t),
            tags=[*self.config.tags, "sequence", *([name] if name else [])],
        )
        interaction = (
            UnattendedInteraction(self.interaction, lambda: self._stop.wait(self.retry_pause_s))
            if sequence.unattended
            else _SequenceInteraction(self.interaction)
        )
        self._engine = Engine(
            self.instruments, config, interaction=interaction, on_event=self._forward
        )
        try:
            result = self._engine.run(block.plan)
        finally:
            self._engine = None
        self._sweeps += result.sweeps
        if result.path is not None:
            self.files.append(result.path)
        self._check_stop()
        ok = result.state is MeasurementState.COMPLETE
        if ok and result.skipped and result.sweeps == 0:
            ok = False
        if ok and result.skipped:
            self._emit(
                LogMessage(
                    "attention",
                    "sequence",
                    f"Sequence: block {index + 1}: {len(result.skipped)} step(s) skipped",
                )
            )
        if not ok:
            text = f"block {index + 1} {result.state.value}: {result.reason or 'no sweeps'}"
            if not sequence.unattended:
                raise _EndError(result.state, text)
            self._emit(LogMessage("attention", "sequence", f"Sequence: {text}"))
        return ok

    def _send(self, sequence: Sequence, block: SettingsBlock, index: int) -> None:
        for role, values in block.settings.items():
            attempt = 0
            while True:
                attempt += 1
                inst = self.instruments.get(role)
                try:
                    if inst is None:
                        raise InstrumentError("not_supported", role, f"no {role} connected")
                    apply_settings(inst, values)
                    break
                except (InstrumentError, TransportError) as exc:
                    label = inst.profile.label if inst is not None else role
                    if sequence.unattended:
                        decision = (
                            ErrorDecision.RETRY if attempt <= RETRIES else ErrorDecision.ABORT
                        )
                        if decision is ErrorDecision.RETRY:
                            self._stop.wait(self.retry_pause_s)
                    else:
                        decision = self.interaction.on_error(
                            StepFailure(
                                index,
                                block.label or "settings",
                                label,
                                getattr(exc, "action", None),
                                getattr(exc, "command", None),
                                str(exc),
                                getattr(exc, "kind", "transport"),
                                attempt,
                            )
                        )
                    self._check_stop()
                    if decision is ErrorDecision.RETRY:
                        continue
                    if decision in (ErrorDecision.SKIP, ErrorDecision.SKIP_ALWAYS):
                        break
                    raise _EndError(
                        MeasurementState.ABORTED, f"block {index + 1}, {label}: {exc}"
                    ) from exc
