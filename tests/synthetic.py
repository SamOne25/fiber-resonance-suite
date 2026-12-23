"""Synthetic test data: spectra, scope traces and legacy (v1) files.

The numbers are invented, but the file structure mirrors the files written by the old
AIO Control program exactly (all metadata values as text, ``param_units`` separate,
``individual_sweeps`` for several sweeps, channel names as a Python literal string).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np

PARAM_UNITS = {
    "measurement": "",
    "resolution": "nm",
    "integration": "Hz",
    "span": "nm",
    "frequency": "Hz",
    "points": "",
    "offset": "dB",
    "reference_lvl": "dBm",
    "central_wl": "nm",
    "voltage": "V",
    "fiberlen": "m",
    "scan_start": "Hz",
    "scan_stop": "Hz",
    "scan_step": "Hz",
    "pulse width": "ns",
}


def spectrum(
    center_nm: float = 1550.0,
    span_nm: float = 2.0,
    points: int = 1001,
    peak_dbm: float = -45.0,
    fwhm_nm: float = 0.08,
    floor_dbm: float = -65.0,
    seed: int = 0,
) -> np.ndarray:
    """Gaussian peak on a flat ASE floor with 1 % noise: columns nm, dBm, mW."""
    rng = np.random.default_rng(seed)
    wl = np.linspace(center_nm - span_nm / 2, center_nm + span_nm / 2, points)
    sigma = fwhm_nm / (2 * np.sqrt(2 * np.log(2)))
    mw = 10 ** (floor_dbm / 10) + 10 ** (peak_dbm / 10) * np.exp(
        -((wl - center_nm) ** 2) / (2 * sigma**2)
    )
    mw *= 1 + 0.01 * rng.standard_normal(points)
    return np.column_stack([wl, 10 * np.log10(mw), mw])


def scope_trace(
    samples: int = 1000, dt: float = 2e-10, channels: tuple[int, ...] = (2, 3)
) -> np.ndarray:
    """Rectangular electrical pulse (CH2) and delayed Gaussian optical pulse (CH3)."""
    t = np.arange(samples) * dt
    out = np.full((samples, 5), np.nan)
    out[:, 0] = t
    if 2 in channels:
        out[:, 2] = np.where((t > 40e-9) & (t < 90e-9), 1.7, -0.45)
    if 3 in channels:
        out[:, 3] = 0.05 * np.exp(-((t - 80e-9) ** 2) / (2 * (8e-9) ** 2))
    return out


def legacy_sweep_meta(nr: int, **overrides: Any) -> dict[str, Any]:
    """One sweep of legacy metadata, all values as text like the old program wrote them."""
    meta: dict[str, Any] = {
        "measurement nr": str(nr),
        "timestamp": f"2025-01-02 19:34:{10 + nr:02d}.000000",
        "resolution": "0.03",
        "central_wl": "1550.0",
        "pulse width": "40.0",
        "integration": "1KHZ",
        "span": "2",
        "frequency": "200040.20000000004",
        "points": "1001",
        "offset": "0.0",
        "reference_lvl": "0.0",
        "voltage": "12.0",
        "fiberlen": "~10000",
        "scan_start": "-",
        "scan_stop": "-",
        "scan_step": "-",
        "instrument": "Anritsu MS9740A",
        "notes": f"Sweep {nr}",
        "osa_column_units": "['[nm]', '[dBm]', '[mW]']",
        "osc_column_units": "['[s]', '[V]', '[V]', '[V]', '[V]']",
        "osc_ch_name": "{1: '', 2: '', 3: '', 4: ''}",
        "param_units": dict(PARAM_UNITS),
    }
    meta.update(overrides)
    return meta


def write_legacy_npz(
    folder: Path,
    name: str,
    sweep_metas: list[dict[str, Any]],
    *,
    with_scope: bool = True,
    peaks: np.ndarray | None = None,
    metadata_in_npz: bool = True,
    json_sidecar: bool = True,
) -> Path:
    """Write a file exactly like AIO Control's ``save_osa`` did."""
    n = len(sweep_metas)
    spectra = np.stack([spectrum(seed=i) for i in range(n)])
    scope = np.stack([scope_trace() for _ in range(n)])
    meta: dict[str, Any] = sweep_metas[0] if n == 1 else {"individual_sweeps": sweep_metas}
    meta = dict(meta)
    meta.setdefault("date", "2025-01-02")
    meta.setdefault("time", "19:35:01")
    if peaks is not None:
        meta["peaks"] = peaks.tolist()
    arrays: dict[str, Any] = {"spectra": spectra}
    if with_scope:
        arrays["scope"] = scope
    if metadata_in_npz:
        arrays["metadata"] = json.dumps(meta)
    if peaks is not None:
        arrays["peaks"] = peaks
    path = folder / f"{name}.npz"
    np.savez_compressed(path, **arrays)
    if json_sidecar:
        (folder / f"{name}.json").write_text(json.dumps(meta, indent=2), encoding="utf-8")
    return path
