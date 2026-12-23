"""Notes edited after the measurement, stored next to the file (decision D6).

The measured data are never rewritten for a note. Changes are kept in a small JSON file next
to the measurement, ``<name>.notes.json``, which works for every format (also old ``.npz``
and ``.npy`` files) and can be read without any program::

    {
      "schema": "frsuite-notes", "schema_version": 1,
      "edited": "2026-12-14T18:00:00",
      "notes": "new text of the measurement note",
      "tags": ["threshold", "grating 3"],
      "sweep_notes": {"3": "fiber touched"},
      "annotations": [{"at": "2026-12-14T18:00:00", "text": "reference for the A/B series"}]
    }

:func:`apply_notes` puts these values into the metadata when a file is opened
(``open_measurement`` does it automatically): ``notes``/``tags`` replace the stored ones
(the original note stays in the measurement file), sweep notes replace the note of that
sweep, ``annotations`` are appended.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from frsuite.core.model import MeasurementMeta
from frsuite.io._atomic import write_json_atomic

__all__ = [
    "NOTES_SCHEMA",
    "NotesEdit",
    "apply_notes",
    "load_notes",
    "notes_path",
    "save_notes",
]

NOTES_SCHEMA = "frsuite-notes"
NOTES_SCHEMAS = (NOTES_SCHEMA, "fbgsuite-notes")  # also files of the former FBG Suite
NOTES_VERSION = 1


def notes_path(measurement_path: str | Path) -> Path:
    """``…/0002_FreqScan_120000.npz`` → ``…/0002_FreqScan_120000.notes.json``."""
    p = Path(measurement_path)
    return p.with_name(p.stem + ".notes.json")


@dataclass
class NotesEdit:
    """Notes changed after the measurement.

    Attributes:
        notes: Note of the whole measurement (``None`` = unchanged).
        tags: Keywords (``None`` = unchanged).
        sweep_notes: Note per sweep (zero-based index → text; empty text removes the note).
        annotations: Dated comments, each ``{"at": iso time, "text": str}``.
        edited: Time of the last change.
    """

    notes: str | None = None
    tags: list[str] | None = None
    sweep_notes: dict[int, str] = field(default_factory=dict)
    annotations: list[dict[str, str]] = field(default_factory=list)
    edited: datetime | None = None

    def to_dict(self) -> dict[str, Any]:
        """JSON content of the notes file."""
        out: dict[str, Any] = {
            "schema": NOTES_SCHEMA,
            "schema_version": NOTES_VERSION,
            "edited": (self.edited or datetime.now()).isoformat(timespec="seconds"),
        }
        if self.notes is not None:
            out["notes"] = self.notes
        if self.tags is not None:
            out["tags"] = list(self.tags)
        if self.sweep_notes:
            out["sweep_notes"] = {str(k): v for k, v in sorted(self.sweep_notes.items())}
        out["annotations"] = [dict(a) for a in self.annotations]
        return out

    @classmethod
    def from_dict(cls, data: Any) -> NotesEdit:
        """Read the JSON content; raises ``ValueError`` if it is not a notes file."""
        if not isinstance(data, dict) or data.get("schema") not in NOTES_SCHEMAS:
            raise ValueError("not a Fiber Resonance Suite notes file")
        notes = data.get("notes")
        tags = data.get("tags")
        sweeps: dict[int, str] = {}
        for k, v in (data.get("sweep_notes") or {}).items():
            try:
                sweeps[int(k)] = str(v)
            except (TypeError, ValueError):
                continue
        ann = [
            {"at": str(a.get("at", "")), "text": str(a.get("text", ""))}
            for a in data.get("annotations") or []
            if isinstance(a, dict) and a.get("text")
        ]
        edited = None
        if isinstance(data.get("edited"), str):
            try:
                edited = datetime.fromisoformat(data["edited"])
            except ValueError:
                edited = None
        return cls(
            notes=None if notes is None else str(notes),
            tags=None if tags is None else [str(t) for t in tags],
            sweep_notes=sweeps,
            annotations=ann,
            edited=edited,
        )


def load_notes(measurement_path: str | Path) -> NotesEdit | None:
    """Read the notes file of a measurement; ``None`` if there is none.

    Raises:
        ValueError: If the file exists but cannot be read.
    """
    p = notes_path(measurement_path)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"notes file {p.name} cannot be read: {exc}") from exc
    return NotesEdit.from_dict(data)


def save_notes(measurement_path: str | Path, edit: NotesEdit) -> Path:
    """Write the notes file atomically (the measurement file is not touched)."""
    edit.edited = datetime.now()
    p = notes_path(measurement_path)
    write_json_atomic(p, edit.to_dict())
    return p


def apply_notes(meta: MeasurementMeta, edit: NotesEdit) -> None:
    """Put edited notes into metadata in memory (see module docstring)."""
    if edit.notes is not None:
        meta.notes = edit.notes
    if edit.tags is not None:
        meta.tags = list(edit.tags)
    for i, text in edit.sweep_notes.items():
        if 0 <= i < len(meta.sweeps):
            meta.sweeps[i].note = text or None
    known = {(a.get("at"), a.get("text")) for a in meta.annotations}
    for a in edit.annotations:
        if (a.get("at"), a.get("text")) not in known:
            meta.annotations.append(dict(a))
