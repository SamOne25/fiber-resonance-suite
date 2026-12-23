"""Find, rescue and resume measurements that ended unexpectedly (crash, power loss).

At program start the GUI calls :func:`find_interrupted` and offers for every entry:
*resume* (``Engine.run(resume=folder)``), *save as is* (:func:`rescue`, state
``recovered``) or *later*.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from frsuite.acquisition.plan import Plan, plan_from_dict
from frsuite.core.model import MeasurementMode, MeasurementState
from frsuite.io.journal import Journal, find_incomplete

__all__ = ["InterruptedMeasurement", "find_interrupted", "load_plan", "rescue"]


@dataclass
class InterruptedMeasurement:
    """Summary of an unfinished journal for the recovery dialog."""

    folder: Path
    name: str
    mode: MeasurementMode
    started: datetime | None
    sweeps_done: int
    sweeps_planned: int | None
    last_event: str | None
    last_event_at: str | None
    demo: bool

    @property
    def resumable(self) -> bool:
        """The plan is stored, so the measurement can be continued."""
        return bool(Journal.open(self.folder).meta.plan.get("kind"))


def find_interrupted(base_dir: Path) -> list[InterruptedMeasurement]:
    """List unfinished measurements below ``base_dir``; unreadable journals are skipped."""
    out = []
    for folder in find_incomplete(base_dir):
        try:
            journal = Journal.open(folder)
        except (OSError, ValueError):
            continue
        last = journal.last_event() or {}
        meta = journal.meta
        out.append(
            InterruptedMeasurement(
                folder=folder,
                name=meta.measurement_id or folder.name,
                mode=meta.mode,
                started=meta.started,
                sweeps_done=len(journal.done_indices()),
                sweeps_planned=meta.status.sweeps_planned,
                last_event=last.get("event"),
                last_event_at=last.get("at"),
                demo=meta.demo,
            )
        )
    return out


def rescue(folder: Path) -> Path | None:
    """Save an unfinished measurement as it is (state ``recovered``)."""
    journal = Journal.open(folder)
    last = journal.last_event() or {}
    reason = f"recovered after an unexpected end (last event: {last.get('event', 'unknown')}"
    if last.get("at"):
        reason += f" at {last['at']}"
    return journal.finalize(MeasurementState.RECOVERED, reason + ")")


def load_plan(folder: Path) -> Plan:
    """Plan of an interrupted measurement (to resume it).

    Raises:
        PlanError: The journal holds no usable plan.
        OSError: The journal cannot be read.
    """
    return plan_from_dict(Journal.open(folder).meta.plan)
