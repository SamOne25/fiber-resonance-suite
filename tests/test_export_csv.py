"""CSV export of raw data and results (German format by default)."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import numpy as np
import pytest

from frsuite.io import open_measurement
from frsuite.io.export_csv import (
    CsvFormat,
    MetadataPlacement,
    export_raw,
    export_results,
    format_value,
)

from synthetic import legacy_sweep_meta, scope_trace, spectrum


def _read(p: Path) -> list[list[str]]:
    with open(p, encoding="utf-8-sig", newline="") as fh:
        return list(csv.reader(fh, delimiter=";"))


@pytest.fixture
def two_files(tmp_path: Path) -> list[Path]:
    s = spectrum()
    np.savez(
        tmp_path / "0001_Spectra_120000.npz",
        spectra=s[None],
        scope=scope_trace()[None],
        metadata=json.dumps(legacy_sweep_meta(1)),
    )
    np.savez(
        tmp_path / "0002_ParamScan_120000.npz",
        spectra=np.stack([s[:100], s[:100]]),
        metadata=json.dumps({"individual_sweeps": [legacy_sweep_meta(1), legacy_sweep_meta(2)]}),
    )
    return [tmp_path / "0001_Spectra_120000.npz", tmp_path / "0002_ParamScan_120000.npz"]


def test_format_value() -> None:
    de = CsvFormat()
    assert format_value(1549.123456789012, de) == "1549,123456789012"
    assert format_value(1549.0, de) == "1549"
    assert format_value(7.5e-07, de) == "7,5e-07"
    assert format_value(float("nan"), de) == ""
    assert format_value(None, de) == ""
    assert format_value(3, de) == "3"
    assert format_value(True, de) == "true"
    assert format_value(1.5, CsvFormat(decimal=".")) == "1.5"
    with pytest.raises(ValueError, match="must differ"):
        CsvFormat(decimal=",", delimiter=",")


def test_raw_export_is_lossless_with_comma(two_files: list[Path], tmp_path: Path) -> None:
    a, b = (open_measurement(p) for p in two_files)
    files = export_raw(tmp_path / "out.csv", [(a, 0), (b, 0), (b, 1)])
    assert [f.name for f in files] == ["out.csv", "out_scope.csv"]
    rows = _read(files[0])
    assert rows[1][0] == "0001_Spectra_120000 #1"
    assert rows[1][3] == "0002_ParamScan_120000 #1"
    header_idx = next(i for i, r in enumerate(rows) if r and r[0] == "wavelength [nm]")
    assert rows[header_idx][:3] == ["wavelength [nm]", "power [dBm]", "power [mW]"]
    # metadata above the data, with decimal comma
    meta_rows = rows[2 : header_idx - 1]
    freq = next(r for r in meta_rows if r[0].startswith("generator.frequency"))
    assert "," in freq[1]
    assert "." not in freq[1]
    # values read back equal the original exactly
    first = rows[header_idx + 1]
    original = a.sweep_spectrum(0)
    assert original is not None
    assert float(first[0].replace(",", ".")) == original[0, 0]
    assert float(first[1].replace(",", ".")) == original[0, 1]
    # shorter sweeps leave empty cells
    last = rows[-1]
    assert last[3:] == ["", "", "", "", "", ""]
    assert len(rows) - header_idx - 1 == original.shape[0]


def test_scope_export_skips_empty_channels(two_files: list[Path], tmp_path: Path) -> None:
    a = open_measurement(two_files[0])
    files = export_raw(tmp_path / "x.csv", [(a, 0)], metadata="none")
    rows = _read(files[1])
    header = rows[2]
    assert header[0] == "time [s]"
    assert all("[V]" in h for h in header[1:])
    assert not any(r and r[0] == "" and len(r) == 1 for r in rows[:2])
    full = export_raw(tmp_path / "y.csv", [(a, 0)], metadata="none", empty_channels=True)
    assert len(_read(full[1])[2]) == 5


def test_metadata_file_and_dot_format(two_files: list[Path], tmp_path: Path) -> None:
    b = open_measurement(two_files[1])
    files = export_raw(
        tmp_path / "m.csv",
        [(b, 1)],
        fmt=CsvFormat(decimal="."),
        metadata=MetadataPlacement.FILE,
        scope=False,
    )
    assert [f.name for f in files] == ["m.csv", "m_metadata.csv"]
    meta = _read(files[1])
    assert meta[0] == ["file", "sweep", "parameter", "value", "unit"]
    freq = next(r for r in meta if r[2] == "generator.frequency")
    assert freq[1] == "2"
    assert "." in freq[3]
    data = _read(files[0])
    assert data[2][0] == "wavelength [nm]"  # no metadata block in the data file


def test_raw_export_without_data_raises(tmp_path: Path) -> None:
    np.savez(tmp_path / "0001_Spectra_120000.npz", metadata=json.dumps(legacy_sweep_meta(1)))
    mf = open_measurement(tmp_path / "0001_Spectra_120000.npz")
    with pytest.raises(ValueError, match="no raw data"):
        export_raw(tmp_path / "e.csv", [(mf, 0)])


def test_results_export(tmp_path: Path) -> None:
    p = export_results(
        tmp_path / "r.csv",
        [{"sweep": 1, "peak_nm": 1550.0123, "ok": True}, {"sweep": 2, "peak_nm": None}],
        parameters={"method": "gauss", "level": 0.5},
    )
    rows = _read(p)
    assert rows[0] == ["parameter", "value"]
    assert rows[2] == ["level", "0,5"]
    header = rows[rows.index([]) + 1]
    assert header == ["sweep", "peak_nm", "ok"]
    assert rows[-2] == ["1", "1550,0123", "true"]
    assert rows[-1] == ["2", "", ""]
