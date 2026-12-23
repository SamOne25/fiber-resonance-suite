"""Tests for the crash-safe journal."""

from __future__ import annotations

import shutil
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from frsuite.core.model import (
    MeasurementMeta,
    MeasurementMode,
    MeasurementState,
    Quantity,
    Source,
    SweepRecord,
)
from frsuite.io import Journal, find_incomplete, open_measurement

from synthetic import scope_trace, spectrum

WHEN = datetime(2026, 12, 6, 12, 0, 0)


def new_journal(tmp_path: Path) -> Journal:
    meta = MeasurementMeta(mode=MeasurementMode.FREQUENCY_SCAN, plan={"frequencies_hz": [1, 2, 3]})
    meta.status.sweeps_planned = 3
    return Journal.create(tmp_path, meta, when=WHEN)


def add_sweep(journal: Journal, i: int, points: int = 1001) -> None:
    record = SweepRecord(index=i, started=datetime.now())
    record.set("generator", "frequency", Quantity(3999.6 + 0.01 * i, "Hz", Source.READBACK))
    record.finished = datetime.now()
    journal.append_sweep(
        record,
        spectrum(points=points, seed=i),
        scope_trace(),
    )


def test_complete_measurement(tmp_path: Path) -> None:
    j = new_journal(tmp_path)
    assert j.folder.name == "0001_FreqScan_120000.partial"
    for i in range(3):
        add_sweep(j, i)
    assert j.done_indices() == {0, 1, 2}
    path = j.finalize()
    assert path is not None
    assert not j.folder.exists()
    mf = open_measurement(path)
    assert mf.meta.status.state is MeasurementState.COMPLETE
    assert mf.meta.status.sweeps_done == 3
    assert mf.spectra.shape == (3, 1001, 3)
    assert mf.peaks is None  # no peaks array in format v2
    assert [s.index for s in mf.meta.sweeps] == [0, 1, 2]
    assert mf.meta.sweeps[2].get("generator", "frequency").value == pytest.approx(3999.62)


def test_abort_keeps_finished_sweeps(tmp_path: Path) -> None:
    j = new_journal(tmp_path)
    add_sweep(j, 0)
    add_sweep(j, 1)
    path = j.finalize(MeasurementState.ABORTED, "stopped by user")
    mf = open_measurement(path)
    assert mf.n_sweeps == 2
    assert mf.meta.status.state is MeasurementState.ABORTED
    assert mf.meta.status.reason == "stopped by user"
    assert mf.meta.status.sweeps_planned == 3


def test_recovery_after_crash(tmp_path: Path) -> None:
    j = new_journal(tmp_path)
    add_sweep(j, 0)
    add_sweep(j, 1)
    # Simulate a crash: a half-written temporary file and a cut-off event line remain.
    (j.folder / ".sweep_00002.npz.tmp").write_bytes(b"garbage")
    with open(j.folder / "events.jsonl", "a", encoding="utf-8") as fh:
        fh.write('{"at": "2026-12-06T15:0')
    del j

    found = find_incomplete(tmp_path)
    assert len(found) == 1
    reopened = Journal.open(found[0])
    assert reopened.done_indices() == {0, 1}
    assert reopened.last_event()["event"] == "sweep"
    path = reopened.finalize(MeasurementState.RECOVERED, "program ended unexpectedly")
    mf = open_measurement(path)
    assert mf.meta.status.state is MeasurementState.RECOVERED
    assert mf.n_sweeps == 2
    assert find_incomplete(tmp_path) == []


def test_resume_continues_numbering(tmp_path: Path) -> None:
    j = new_journal(tmp_path)
    add_sweep(j, 0)
    j2 = Journal.open(j.folder)
    todo = [i for i in range(3) if i not in j2.done_indices()]
    assert todo == [1, 2]
    for i in todo:
        add_sweep(j2, i)
    mf = open_measurement(j2.finalize())
    assert mf.n_sweeps == 3


def test_different_sweep_lengths_are_padded(tmp_path: Path) -> None:
    j = new_journal(tmp_path)
    add_sweep(j, 0, points=501)
    add_sweep(j, 1, points=1001)
    mf = open_measurement(j.finalize())
    assert mf.spectra.shape == (2, 1001, 3)
    assert mf.meta.sweeps[0].n_points == 501
    assert np.isnan(mf.spectra[0, 501:]).all()


def test_empty_journal_is_removed(tmp_path: Path) -> None:
    j = new_journal(tmp_path)
    assert j.finalize(MeasurementState.ABORTED) is None
    assert not j.folder.exists()


def test_unreadable_sweep_file_is_skipped(tmp_path: Path) -> None:
    j = new_journal(tmp_path)
    add_sweep(j, 0)
    add_sweep(j, 1)
    shutil.copy(j.folder / "sweep_00000.npz", j.folder / "sweep_00007.npz")
    (j.folder / "sweep_00007.npz").write_bytes(b"not a zip")
    mf = open_measurement(j.finalize(MeasurementState.RECOVERED))
    assert mf.n_sweeps == 2
