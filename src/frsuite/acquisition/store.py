"""Where measured sweeps go: crash-safe journal, memory, or nowhere (live mode)."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path
from typing import Protocol

import numpy as np

from frsuite.core.model import (
    FloatArray,
    Measurement,
    MeasurementMeta,
    MeasurementState,
    SweepRecord,
)
from frsuite.io.format_v2 import save_measurement, stack_padded
from frsuite.io.journal import Journal

__all__ = ["JournalStore", "MemoryStore", "NullStore", "Store"]


class Store(Protocol):
    """Destination of the sweeps of one measurement."""

    saves: bool

    @property
    def sweeps(self) -> int:
        """Number of stored sweeps."""

    def append(
        self, record: SweepRecord, spectrum: FloatArray | None, scope: FloatArray | None
    ) -> None:
        """Store one sweep."""

    def finalize(self, state: MeasurementState, reason: str | None) -> Path | None:
        """Write the final file; returns its path (``None`` = nothing saved)."""

    def discard(self) -> None:
        """Throw away everything (user answered "don't save")."""


class JournalStore:
    """Every sweep is written immediately to the journal (decision B10)."""

    saves = True

    def __init__(self, journal: Journal) -> None:
        """Wrap a journal."""
        self.journal = journal
        self.sweeps = len(journal.done_indices())

    def append(
        self, record: SweepRecord, spectrum: FloatArray | None, scope: FloatArray | None
    ) -> None:
        """Write the sweep file (atomic, flushed)."""
        self.journal.append_sweep(record, spectrum, scope)
        self.sweeps += 1

    def finalize(self, state: MeasurementState, reason: str | None) -> Path | None:
        """Merge the journal into the final file and remove it."""
        return self.journal.finalize(state, reason)

    def discard(self) -> None:
        """Delete the journal."""
        self.journal.log_event("discarded")
        shutil.rmtree(self.journal.folder, ignore_errors=True)
        self.sweeps = 0


class MemoryStore:
    """Sweeps are kept in memory and written at the end (crash-safe saving off)."""

    saves = True

    def __init__(self, meta: MeasurementMeta, base_dir: Path, *, sidecar_json: bool = True) -> None:
        """Create the store."""
        self.meta = meta
        self.base_dir = Path(base_dir)
        self.sidecar_json = sidecar_json
        self.records: list[SweepRecord] = []
        self.spectra: list[FloatArray | None] = []
        self.scopes: list[FloatArray | None] = []

    @property
    def sweeps(self) -> int:
        """Number of sweeps."""
        return len(self.records)

    def append(
        self, record: SweepRecord, spectrum: FloatArray | None, scope: FloatArray | None
    ) -> None:
        """Keep the sweep."""
        if spectrum is not None:
            record.n_points = int(spectrum.shape[0])
        if scope is not None:
            record.n_samples = int(scope.shape[0])
        self.records.append(record)
        self.spectra.append(spectrum)
        self.scopes.append(scope)

    @staticmethod
    def _stack(items: list[FloatArray | None], columns: int) -> FloatArray | None:
        if all(a is None for a in items):
            return None
        filler = np.full((1, columns), np.nan)
        return stack_padded([a if a is not None else filler for a in items])

    def finalize(self, state: MeasurementState, reason: str | None) -> Path | None:
        """Write the measurement under a new name."""
        if not self.records:
            return None
        meta = self.meta
        for i, r in enumerate(self.records):
            r.index = i
        meta.sweeps = self.records
        meta.finished = datetime.now()
        meta.status.state = state
        meta.status.reason = reason
        meta.status.at = meta.finished
        meta.status.sweeps_done = len(self.records)
        measurement = Measurement(meta, self._stack(self.spectra, 3), self._stack(self.scopes, 5))
        return save_measurement(measurement, self.base_dir, sidecar_json=self.sidecar_json)

    def discard(self) -> None:
        """Forget everything."""
        self.records.clear()
        self.spectra.clear()
        self.scopes.clear()


class NullStore:
    """Nothing is saved (live mode, no folder)."""

    saves = False

    def __init__(self) -> None:
        """Create the store."""
        self.sweeps = 0

    def append(
        self, record: SweepRecord, spectrum: FloatArray | None, scope: FloatArray | None
    ) -> None:
        """Count the sweep."""
        self.sweeps += 1

    def finalize(self, state: MeasurementState, reason: str | None) -> Path | None:
        """Nothing to write."""
        return None

    def discard(self) -> None:
        """Nothing to discard."""
        self.sweeps = 0
