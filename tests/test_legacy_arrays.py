"""Older and unusual array layouts are read into the current shapes."""

from __future__ import annotations

import json
import pickle
from pathlib import Path

import numpy as np
import pytest

from frsuite.core.model import MeasurementMode, Source
from frsuite.io import open_measurement
from frsuite.io.legacy_arrays import (
    UnsafeContentError,
    normalize_array,
    normalized_shape,
    read_object_member,
)

from synthetic import legacy_sweep_meta, spectrum


def notes_text(mf: object) -> str:
    return " | ".join(t for _, t in mf.notes)  # type: ignore[attr-defined]


def _meta(**kw: object) -> str:
    return json.dumps(legacy_sweep_meta(1, **kw))


@pytest.mark.parametrize(
    ("key", "shape", "expected"),
    [
        ("spectra", (100, 3), (1, 100, 3)),
        ("spectra", (2, 100, 2), (2, 100, 3)),
        ("spectra", (2, 100, 4), (2, 100, 3)),
        ("spectra", (1, 10, 1), None),
        ("scope", (500, 3), (1, 500, 5)),
        ("scope", (2, 500, 5), (2, 500, 5)),
        ("peaks", (3,), (1, 3)),
        ("peaks", (4, 3), (4, 3)),
        ("peaks", (4,), (1, 3)),
        ("spectra", (), None),
    ],
)
def test_normalized_shape(key: str, shape: tuple[int, ...], expected: object) -> None:
    assert normalized_shape(key, shape) == expected


def test_two_column_spectrum_gets_mw() -> None:
    a = normalize_array("spectra", np.array([[1550.0, -30.0], [1550.1, -20.0]]))
    assert a.shape == (1, 2, 3)
    assert a[0, 1, 2] == pytest.approx(0.01)


def test_scope_with_few_channels_is_padded() -> None:
    a = normalize_array("scope", np.ones((1, 4, 3)))
    assert a.shape == (1, 4, 5)
    assert np.all(np.isnan(a[:, :, 3:]))


def test_2d_spectrum_and_2col(tmp_path: Path) -> None:
    np.savez(tmp_path / "0001_Spectra_120000.npz", spectra=spectrum()[:, :2], metadata=_meta())
    mf = open_measurement(tmp_path / "0001_Spectra_120000.npz")
    assert mf.shapes["spectra"] == (1, spectrum().shape[0], 3)
    assert mf.spectra is not None
    assert mf.spectra.shape == mf.shapes["spectra"]
    assert "older shape" in notes_text(mf)


def test_scope_none_is_info_not_error(tmp_path: Path) -> None:
    np.savez(
        tmp_path / "0001_Spectra_120000.npz",
        spectra=spectrum()[None],
        scope=np.array(None, dtype=object),
        metadata=_meta(),
    )
    mf = open_measurement(tmp_path / "0001_Spectra_120000.npz")
    assert not mf.has("scope")
    assert all(level != "error" for level, _ in mf.notes)
    assert "stored empty" in notes_text(mf)


def test_scope_snapshot_with_data_key(tmp_path: Path) -> None:
    np.savez_compressed(tmp_path / "scope_snap.npz", data=np.random.default_rng(1).random((300, 5)))
    mf = open_measurement(tmp_path / "scope_snap.npz")
    assert mf.meta.mode is MeasurementMode.SCOPE_SNAPSHOT
    assert mf.members["scope"] == "data"
    trace = mf.sweep_scope(0)
    assert trace is not None
    assert trace.shape == (300, 5)


def test_unnamed_arr_0_spectrum(tmp_path: Path) -> None:
    np.savez(tmp_path / "0003_Spectra_120000.npz", spectrum())
    mf = open_measurement(tmp_path / "0003_Spectra_120000.npz")
    assert mf.has("spectra")
    assert mf.members["spectra"] == "arr_0"


def test_ragged_sweeps_are_padded(tmp_path: Path) -> None:
    s = spectrum()
    arr = np.empty(2, dtype=object)
    arr[0], arr[1] = s, s[:50]
    np.savez(tmp_path / "0004_ParamScan_120000.npz", spectra=arr, metadata=_meta())
    mf = open_measurement(tmp_path / "0004_ParamScan_120000.npz")
    assert mf.shapes["spectra"] == (2, s.shape[0], 3)
    assert "spectra" in mf.ragged
    second = mf.sweep_spectrum(1)
    assert second is not None
    assert second.shape == (50, 3)


def test_pickled_metadata_dict(tmp_path: Path) -> None:
    np.savez(
        tmp_path / "0005_Spectra_120000.npz",
        spectra=spectrum()[None],
        metadata=np.array(legacy_sweep_meta(1), dtype=object),
    )
    mf = open_measurement(tmp_path / "0005_Spectra_120000.npz")
    q = mf.meta.sweeps[0].get("generator", "frequency")
    assert q is not None
    assert q.ok


class _Evil:
    def __reduce__(self) -> tuple[object, tuple[str]]:
        return (print, ("pwned",))


def test_restricted_unpickler_refuses_code(tmp_path: Path) -> None:
    arr = np.empty(1, dtype=object)
    arr[0] = _Evil()
    np.savez(tmp_path / "evil.npz", spectra=arr)
    with pytest.raises(UnsafeContentError):
        read_object_member(tmp_path / "evil.npz", "spectra")
    mf = open_measurement(tmp_path / "evil.npz")
    assert not mf.has("spectra")
    assert "Python objects" in notes_text(mf)


def test_damaged_file_message(tmp_path: Path) -> None:
    p = tmp_path / "0006_Spectra_120000.npz"
    p.write_bytes(b"definitely not a zip")
    with pytest.raises(ValueError, match="damaged"):
        open_measurement(p)


def test_top_level_settings_apply_to_all_sweeps(tmp_path: Path) -> None:
    meta = {"individual_sweeps": [{"central_wl": "1550"}, {"central_wl": "1551"}], "span": "2"}
    peaks = np.array([[100.0, -40.0, 1550.0], [200.0, -40.0, 1551.0]])
    np.savez(
        tmp_path / "0007_FreqScan_120000.npz",
        spectra=np.stack([spectrum()] * 2),
        peaks=peaks,
        metadata=json.dumps(meta),
    )
    mf = open_measurement(tmp_path / "0007_FreqScan_120000.npz")
    for i, sweep in enumerate(mf.meta.sweeps):
        span = sweep.get("osa", "span")
        assert span is not None
        assert span.value == 2.0
        f = sweep.get("generator", "frequency")
        assert f is not None
        assert f.ok
        assert f.value == peaks[i, 0]
        assert f.source is Source.DERIVED
    assert "taken from the 'peaks' array" in notes_text(mf)
    assert "Generator frequency missing" not in notes_text(mf)


def test_pickle_is_never_used_for_plain_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom(*_a: object, **_k: object) -> None:
        raise AssertionError("pickle must not be used")

    monkeypatch.setattr(pickle, "load", boom)
    np.savez(tmp_path / "0008_Spectra_120000.npz", spectra=spectrum()[None], metadata=_meta())
    mf = open_measurement(tmp_path / "0008_Spectra_120000.npz")
    assert mf.spectra is not None
