"""File format version 2: ``.npz`` (arrays + metadata) with a ``.json`` sidecar.

Content of the ``.npz`` (described in ``docs/file_format.md``):

=========== ===================== ==============================================
Key         Shape                 Content
=========== ===================== ==============================================
spectra     (sweeps, points, 3)   wavelength [nm], power [dBm], power [mW]
scope       (sweeps, samples, 5)  time [s], CH1..CH4 [V] (not recorded = NaN)
metadata    ()                    metadata (schema version 2) as JSON text
=========== ===================== ==============================================

``scope`` is optional. The ``peaks`` array of legacy files is not written any more: the raw
peak of each sweep is stored in the sweep results (``peak_power_raw``, ``peak_wavelength_raw``)
and the frequency in the sweep settings, so the information is not duplicated.

If sweeps have different lengths (e.g. the
parameter scan changes the number of OSA points), shorter sweeps are padded with NaN;
``SweepRecord.n_points`` / ``n_samples`` hold the valid lengths.

The ``.json`` next to the ``.npz`` holds the same metadata so they can be read without
any program. When both exist, the metadata inside the ``.npz`` are authoritative.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

import numpy as np

from frsuite.core.model import FloatArray, Measurement, MeasurementMeta, Quantity, Source
from frsuite.io._atomic import json_default, write_json_atomic, write_npz_atomic
from frsuite.io.naming import next_measurement_stem

__all__ = ["metadata_json", "save_measurement", "stack_padded", "write_measurement"]

log = logging.getLogger(__name__)


def metadata_json(meta: MeasurementMeta) -> str:
    """Serialise metadata to the JSON text stored inside the ``.npz``."""
    return json.dumps(meta.to_dict(), ensure_ascii=False, default=json_default)


def stack_padded(arrays: Sequence[FloatArray]) -> FloatArray:
    """Stack 2-D arrays of possibly different length along a new first axis.

    Shorter arrays are padded with NaN at the end of axis 0.

    Args:
        arrays: Arrays of shape (n_i, columns) with the same number of columns.

    Returns:
        Array of shape (len(arrays), max(n_i), columns).

    Raises:
        ValueError: If the list is empty or the column counts differ.
    """
    if not arrays:
        raise ValueError("Nothing to stack.")
    cols = {a.shape[1] for a in arrays}
    if len(cols) != 1:
        raise ValueError(f"Arrays have different column counts: {sorted(cols)}.")
    n_max = max(a.shape[0] for a in arrays)
    out = np.full((len(arrays), n_max, cols.pop()), np.nan, dtype=float)
    for i, a in enumerate(arrays):
        out[i, : a.shape[0]] = a
    return out


def _peaks_to_results(measurement: Measurement) -> None:
    """Move a legacy ``peaks`` array into the sweep results (without overwriting results)."""
    peaks = measurement.peaks
    if peaks is None:
        return
    for sweep, row in zip(measurement.meta.sweeps, peaks, strict=False):
        sweep.results.setdefault("peak_power_raw", Quantity(float(row[1]), "dBm", Source.LEGACY))
        sweep.results.setdefault(
            "peak_wavelength_raw", Quantity(float(row[2]), "nm", Source.LEGACY)
        )


def write_measurement(
    measurement: Measurement, npz_path: Path, *, sidecar_json: bool = True
) -> Path:
    """Write a measurement to the given ``.npz`` path (atomically) plus optional ``.json``.

    Args:
        measurement: Measurement to write.
        npz_path: Target path ending in ``.npz``. An existing file is not overwritten.
        sidecar_json: Also write the metadata as ``.json`` next to the ``.npz``.

    Returns:
        The path of the ``.npz`` file.

    Raises:
        FileExistsError: If the target already exists.
        ValueError: If the arrays are inconsistent.
    """
    npz_path = Path(npz_path)
    if npz_path.suffix != ".npz":
        raise ValueError(f"Expected a .npz path, got '{npz_path}'.")
    if npz_path.exists():
        raise FileExistsError(f"'{npz_path}' already exists; measurements are never overwritten.")
    problems = measurement.validate()
    if problems:
        raise ValueError("Inconsistent measurement: " + " ".join(problems))
    if measurement.meta.measurement_id is None:
        measurement.meta.measurement_id = npz_path.stem

    _peaks_to_results(measurement)
    arrays: dict[str, object] = {k: v for k, v in measurement.arrays().items() if k != "peaks"}
    arrays["metadata"] = np.array(metadata_json(measurement.meta))
    write_npz_atomic(npz_path, arrays)
    if sidecar_json:
        write_json_atomic(npz_path.with_suffix(".json"), measurement.meta.to_dict())
    log.info("Saved measurement %s (%d sweeps).", npz_path, measurement.n_sweeps)
    return npz_path


def save_measurement(
    measurement: Measurement,
    base_dir: Path,
    *,
    when: datetime | None = None,
    sidecar_json: bool = True,
) -> Path:
    """Save a measurement under a new, free name in the standard folder layout.

    Args:
        measurement: Measurement to save.
        base_dir: Base folder chosen by the user.
        when: Time used for the date folder and name (default: start of the measurement,
            otherwise now).
        sidecar_json: Also write the ``.json`` sidecar.

    Returns:
        The path of the written ``.npz`` file.
    """
    meta = measurement.meta
    when = when or meta.started or datetime.now()
    stem = next_measurement_stem(base_dir, meta.mode, when, demo=meta.demo)
    meta.measurement_id = stem.name
    return write_measurement(measurement, stem.with_suffix(".npz"), sidecar_json=sidecar_json)
