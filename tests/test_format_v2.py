"""Tests for file format version 2 and file naming."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest

from frsuite.core.model import Measurement, MeasurementMode
from frsuite.io import open_measurement, save_measurement, write_measurement
from frsuite.io.format_v2 import stack_padded
from frsuite.io.naming import next_measurement_stem, parse_measurement_name

from synthetic import scope_trace, spectrum
from test_model import make_meta


def make_measurement(n: int = 2) -> Measurement:
    return Measurement(
        make_meta(n),
        spectra=np.stack([spectrum(seed=i) for i in range(n)]),
        scope=np.stack([scope_trace() for _ in range(n)]),
        peaks=np.array([[2000.3 + 0.1 * i, -45.0, 1550.0] for i in range(n)]),
    )


def test_save_and_reopen(tmp_path: Path) -> None:
    m = make_measurement()
    path = save_measurement(m, tmp_path)
    assert path == tmp_path / "20261206" / "FreqScan" / "0001_FreqScan_150000.npz"
    assert path.with_suffix(".json").exists()

    mf = open_measurement(path)
    assert mf.format == "v2"
    assert not mf.is_loaded  # arrays are loaded lazily
    assert mf.n_sweeps == 2
    assert mf.meta.to_dict() == m.meta.to_dict()
    assert np.array_equal(mf.spectra, m.spectra)
    assert np.array_equal(mf.scope, m.scope, equal_nan=True)
    assert mf.peaks is None  # moved into the sweep results
    res = mf.meta.sweeps[1].results
    assert res["peak_power_raw"].value == -45.0
    assert res["peak_wavelength_raw"].to("nm") == 1550.0
    assert mf.is_loaded
    mf.unload()
    assert not mf.is_loaded


def test_sidecar_json_equals_npz_metadata(tmp_path: Path) -> None:
    path = save_measurement(make_measurement(), tmp_path)
    side = json.loads(path.with_suffix(".json").read_text(encoding="utf-8"))
    with np.load(path) as z:
        inner = json.loads(str(z["metadata"]))
    assert side == inner


def test_never_overwrite(tmp_path: Path) -> None:
    m = make_measurement()
    first = save_measurement(m, tmp_path)
    second = save_measurement(make_measurement(), tmp_path)
    assert first != second
    assert second.name.startswith("0002_")
    with pytest.raises(FileExistsError):
        write_measurement(make_measurement(), first)


def test_inconsistent_measurement_is_rejected(tmp_path: Path) -> None:
    m = make_measurement(2)
    m.peaks = np.zeros((5, 3))
    with pytest.raises(ValueError, match="Inconsistent"):
        write_measurement(m, tmp_path / "x.npz")
    assert not (tmp_path / "x.npz").exists()


def test_demo_prefix_and_names(tmp_path: Path) -> None:
    when = datetime(2026, 12, 6, 9, 8, 7)
    stem = next_measurement_stem(tmp_path, MeasurementMode.MULTI_FREQUENCY_HOP, when, demo=True)
    assert stem.name == "DEMO_0001_FreqHop_090807"
    parsed = parse_measurement_name(stem.name)
    assert parsed is not None
    assert parsed.demo
    assert parsed.mode is MeasurementMode.MULTI_FREQUENCY_HOP
    assert parse_measurement_name("0002_FreqScan_120000").number == 2
    assert parse_measurement_name("Spektrum_0001_142531") is None


def test_partial_folder_reserves_number(tmp_path: Path) -> None:
    when = datetime(2026, 12, 6, 9, 0, 0)
    folder = tmp_path / "20261206" / "FreqScan"
    folder.mkdir(parents=True)
    (folder / "0004_FreqScan_080000.partial").mkdir()
    stem = next_measurement_stem(tmp_path, MeasurementMode.FREQUENCY_SCAN, when)
    assert stem.name.startswith("0005_")


def test_stack_padded() -> None:
    a = np.ones((3, 2))
    b = np.ones((5, 2))
    out = stack_padded([a, b])
    assert out.shape == (2, 5, 2)
    assert np.isnan(out[0, 3:]).all()
    assert not np.isnan(out[1]).any()
    with pytest.raises(ValueError, match="column counts"):
        stack_padded([np.ones((2, 2)), np.ones((2, 3))])
    with pytest.raises(ValueError, match="Nothing"):
        stack_padded([])
