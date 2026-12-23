"""Crash-safe journal used while a measurement is running.

While measuring, every finished sweep is written immediately into a folder next to the
final file::

    <base>/<YYYYMMDD>/<Label>/0003_FreqScan_120000.partial/
        header.json          metadata of the measurement (without sweeps)
        events.jsonl         one JSON line per event (started, sweep, paused, error ...)
        sweep_00000.npz      arrays + sweep record of sweep 0
        sweep_00001.npz      ...

Each file is written atomically and flushed to disk before the next sweep starts, so after
a crash or power loss every finished sweep is still there. At the end, :meth:`Journal.finalize`
merges the sweeps into the final ``.npz`` + ``.json`` and removes the folder. After an
unexpected end, :func:`find_incomplete` lists unfinished journals and
:meth:`Journal.finalize` with state ``recovered`` rescues them; :meth:`Journal.done_indices`
tells a resuming measurement which steps are already done.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from frsuite.core.model import (
    FloatArray,
    Measurement,
    MeasurementMeta,
    MeasurementState,
    SweepRecord,
)
from frsuite.io._atomic import json_default, write_json_atomic, write_npz_atomic
from frsuite.io.format_v2 import stack_padded, write_measurement
from frsuite.io.naming import next_measurement_stem

__all__ = ["PARTIAL_SUFFIX", "Journal", "JournalSweep", "find_incomplete"]

log = logging.getLogger(__name__)

PARTIAL_SUFFIX = ".partial"
_HEADER = "header.json"
_EVENTS = "events.jsonl"


@dataclass
class JournalSweep:
    """One sweep as stored in the journal."""

    record: SweepRecord
    spectrum: FloatArray | None
    scope: FloatArray | None


class Journal:
    """Journal of one running (or interrupted) measurement.

    Create a new journal with :meth:`create`, reopen an existing one with :meth:`open`.
    """

    def __init__(self, folder: Path, meta: MeasurementMeta) -> None:
        """Wrap an existing journal folder; use :meth:`create` or :meth:`open` instead."""
        self.folder = Path(folder)
        self.meta = meta

    # ------------------------------------------------------------------ create / open
    @classmethod
    def create(
        cls, base_dir: Path, meta: MeasurementMeta, *, when: datetime | None = None
    ) -> Journal:
        """Start a journal for a new measurement under a free name.

        Args:
            base_dir: Base folder chosen by the user.
            meta: Metadata of the measurement (sweeps are added later).
            when: Start time (default: now). Also stored as ``meta.started`` if unset.

        Returns:
            The new journal.
        """
        when = when or meta.started or datetime.now()
        meta.started = meta.started or when
        meta.status.state = MeasurementState.IN_PROGRESS
        stem = next_measurement_stem(base_dir, meta.mode, when, demo=meta.demo)
        meta.measurement_id = stem.name
        folder = stem.with_name(stem.name + PARTIAL_SUFFIX)
        folder.mkdir(parents=False, exist_ok=False)
        journal = cls(folder, meta)
        journal.write_header()
        journal.log_event("started", mode=meta.mode.value)
        log.info("Journal started: %s", folder)
        return journal

    @classmethod
    def open(cls, folder: Path) -> Journal:
        """Reopen an existing journal folder (for recovery or resuming)."""
        folder = Path(folder)
        with open(folder / _HEADER, encoding="utf-8") as fh:
            meta = MeasurementMeta.from_dict(json.load(fh))
        return cls(folder, meta)

    @property
    def final_npz(self) -> Path:
        """Path of the final ``.npz`` file this journal will become."""
        return self.folder.with_name(self.folder.name[: -len(PARTIAL_SUFFIX)] + ".npz")

    # ------------------------------------------------------------------ writing
    def write_header(self) -> None:
        """(Re)write the measurement metadata, e.g. after the plan was extended."""
        data = self.meta.to_dict()
        data["sweeps"] = []  # sweeps live in their own files
        write_json_atomic(self.folder / _HEADER, data)

    def log_event(self, kind: str, **data: Any) -> None:
        """Append one event line (flushed to disk immediately)."""
        line = json.dumps(
            {"at": datetime.now().isoformat(), "event": kind, **data},
            ensure_ascii=False,
            default=json_default,
        )
        with open(self.folder / _EVENTS, "a", encoding="utf-8") as fh:
            fh.write(line + "\n")
            fh.flush()
            os.fsync(fh.fileno())

    def append_sweep(
        self,
        record: SweepRecord,
        spectrum: FloatArray | None = None,
        scope: FloatArray | None = None,
    ) -> Path:
        """Store one finished sweep immediately.

        Args:
            record: Sweep metadata; ``record.index`` determines the file name.
            spectrum: Array (points, 3) or ``None``.
            scope: Array (samples, 5) or ``None``.

        Returns:
            Path of the written sweep file.
        """
        arrays: dict[str, Any] = {}
        if spectrum is not None:
            arrays["spectrum"] = np.asarray(spectrum, dtype=float)
            record.n_points = int(arrays["spectrum"].shape[0])
        if scope is not None:
            arrays["scope"] = np.asarray(scope, dtype=float)
            record.n_samples = int(arrays["scope"].shape[0])
        arrays["record"] = np.array(json.dumps(record.to_dict(), default=json_default))
        path = self.folder / f"sweep_{record.index:05d}.npz"
        write_npz_atomic(path, arrays)
        self.log_event("sweep", index=record.index)
        return path

    # ------------------------------------------------------------------ reading
    def sweep_files(self) -> list[Path]:
        """Sweep files present in the journal, sorted by index."""
        return sorted(self.folder.glob("sweep_*.npz"))

    def done_indices(self) -> set[int]:
        """Indices of all sweeps already stored (used to resume a measurement)."""
        out: set[int] = set()
        for p in self.sweep_files():
            try:
                out.add(int(p.stem.split("_")[1]))
            except (IndexError, ValueError):
                continue
        return out

    def read_sweeps(self) -> list[JournalSweep]:
        """Read all stored sweeps. Unreadable files are skipped with a warning."""
        sweeps: list[JournalSweep] = []
        for p in self.sweep_files():
            try:
                with np.load(p, allow_pickle=False) as z:
                    record = SweepRecord.from_dict(json.loads(str(z["record"])))
                    sweeps.append(
                        JournalSweep(
                            record,
                            np.asarray(z["spectrum"]) if "spectrum" in z else None,
                            np.asarray(z["scope"]) if "scope" in z else None,
                        )
                    )
            except (OSError, ValueError, KeyError) as exc:
                log.warning("Skipping unreadable journal file %s: %s", p, exc)
        sweeps.sort(key=lambda s: s.record.index)
        return sweeps

    def last_event(self) -> dict[str, Any] | None:
        """Return the last event written, or ``None``."""
        path = self.folder / _EVENTS
        if not path.exists():
            return None
        last = None
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                if line.strip():
                    try:
                        last = json.loads(line)
                    except ValueError:
                        continue  # a line cut off by a crash
        return last

    # ------------------------------------------------------------------ finishing
    def build_measurement(self) -> Measurement:
        """Assemble a :class:`Measurement` from all stored sweeps (indices renumbered 0..n-1)."""
        sweeps = self.read_sweeps()
        meta = self.meta
        records = []
        for new_index, s in enumerate(sweeps):
            s.record.index = new_index
            if s.scope is not None:
                s.record.n_samples = int(s.scope.shape[0])
            records.append(s.record)
        meta.sweeps = records

        def collect(attr: str, columns: int) -> FloatArray | None:
            items = [getattr(s, attr) for s in sweeps]
            if all(a is None for a in items):
                return None
            filler = np.full((1, columns), np.nan)
            return stack_padded([a if a is not None else filler for a in items])

        spectra = collect("spectrum", 3)
        scope = collect("scope", 5)
        return Measurement(meta, spectra, scope)

    def finalize(
        self,
        state: MeasurementState = MeasurementState.COMPLETE,
        reason: str | None = None,
        *,
        sidecar_json: bool = True,
        keep_journal: bool = False,
    ) -> Path | None:
        """Write the final file from the journal and remove the journal folder.

        Args:
            state: Final state (complete, aborted, failed, recovered).
            reason: Explanation for aborted/failed/recovered.
            sidecar_json: Also write the ``.json`` sidecar.
            keep_journal: Keep the journal folder (for debugging).

        Returns:
            Path of the final ``.npz``, or ``None`` if the journal had no sweeps
            (the empty journal is removed).
        """
        measurement = self.build_measurement()
        meta = measurement.meta
        now = datetime.now()
        if not meta.sweeps:
            log.info("Journal %s has no sweeps; nothing to save.", self.folder)
            if not keep_journal:
                shutil.rmtree(self.folder, ignore_errors=True)
            return None
        meta.status.state = state
        meta.status.reason = reason
        meta.status.at = now
        meta.status.sweeps_done = len(meta.sweeps)
        if meta.finished is None:
            last = max((s.finished for s in meta.sweeps if s.finished), default=None)
            meta.finished = now if state is MeasurementState.COMPLETE or last is None else last
        self.log_event("finalized", state=state.value, reason=reason)
        path = write_measurement(measurement, self.final_npz, sidecar_json=sidecar_json)
        if not keep_journal:
            shutil.rmtree(self.folder, ignore_errors=True)
        return path


def find_incomplete(base_dir: Path) -> list[Path]:
    """Find unfinished journals below ``base_dir`` (``<base>/<date>/<label>/*.partial``)."""
    base = Path(base_dir)
    if not base.is_dir():
        return []
    return sorted(p for p in base.glob(f"*/*/*{PARTIAL_SUFFIX}") if (p / _HEADER).exists())
