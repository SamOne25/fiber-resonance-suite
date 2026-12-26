"""Temperature and strain per grating and sweep, and the stored calibrations (no Qt here).

The calibrations are kept in ``calibrations.json`` in the configuration folder and are found
again by the wavelength of the grating (:func:`~frsuite.analysis.sensing.assign_calibrations`).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt

from frsuite.analysis.fbg_finder import Grating
from frsuite.analysis.sensing import Calibration, assign_calibrations

__all__ = [
    "SHOW_SENSORS",
    "SensorSeries",
    "load_calibrations",
    "save_calibrations",
    "sensor_series",
]

log = logging.getLogger(__name__)

SHOW_SENSORS = False
"""View *Temperature / strain* and its page in the reports; see ``docs/parked``."""

FloatArray = npt.NDArray[np.float64]


def load_calibrations(path: Path | None) -> list[Calibration]:
    """Stored calibrations (empty if there are none; damaged entries are skipped)."""
    if path is None or not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.warning("Calibrations %s cannot be read: %s", path, exc)
        return []
    out = []
    for d in data if isinstance(data, list) else []:
        try:
            out.append(Calibration.from_dict(d))
        except (ValueError, AttributeError) as exc:
            log.warning("Calibration skipped: %s", exc)
    return out


def save_calibrations(path: Path | None, calibrations: Sequence[Calibration]) -> None:
    """Store the calibrations as JSON.

    Raises:
        OSError: If the file cannot be written.
    """
    if path is None:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps([c.to_dict() for c in calibrations], indent=2, ensure_ascii=False)
    path.write_text(text, encoding="utf-8")


@dataclass
class SensorSeries:
    """One grating over all sweeps.

    Attributes:
        number: Number of the grating in the finder table (from 1).
        grating: The grating.
        wavelength_nm: Wavelength per sweep (NaN = not found).
        lambda0_nm: Reference wavelength used.
        calibration: Calibration used.
        stored: False if only the typical sensitivity is used.
        value: Temperature or strain per sweep.
    """

    number: int
    grating: Grating
    wavelength_nm: FloatArray
    lambda0_nm: float
    calibration: Calibration
    stored: bool
    value: FloatArray

    @property
    def shift_pm(self) -> FloatArray:
        """λ − λ₀ in pm."""
        return (self.wavelength_nm - self.lambda0_nm) * 1e3

    @property
    def label(self) -> str:
        """``"FBG 2 (1545.23 nm)"``."""
        return f"FBG {self.number} ({self.grating.lines[0].wavelength_nm:.2f} nm)"


def sensor_series(
    gratings: Sequence[Grating], n_sweeps: int, calibrations: Sequence[Calibration]
) -> list[SensorSeries]:
    """Temperature or strain of every grating (typical sensitivity without a calibration)."""
    out: list[SensorSeries] = []
    starts = [g.lines[0].wavelength_nm for g in gratings]
    assigned = assign_calibrations(calibrations, starts)
    for k, (g, first, cal) in enumerate(zip(gratings, starts, assigned, strict=True), 1):
        wl = g.wavelengths(n_sweeps)
        stored = cal is not None
        cal = cal or Calibration.typical(round(first, 3))
        lam0 = cal.lambda0_nm if cal.lambda0_nm is not None else first
        out.append(SensorSeries(k, g, wl, lam0, cal, stored, cal.values(wl, lam0)))
    return out
