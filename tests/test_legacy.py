"""Tests for reading legacy files (AIO Control format version 1, .npy of the first version)."""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest

from frsuite.core.model import ChannelRole, MeasurementMode, MeasurementState, Source, Status
from frsuite.io import NotAMeasurementError, open_measurement, save_measurement

from synthetic import legacy_sweep_meta, spectrum, write_legacy_npz


def notes_text(mf: object) -> str:
    return " | ".join(msg for _, msg in mf.notes)  # type: ignore[attr-defined]


def test_single_sweep_file(tmp_path: Path) -> None:
    path = write_legacy_npz(tmp_path, "0010_Spectra_183111", [legacy_sweep_meta(1)])
    mf = open_measurement(path)
    assert mf.format == "npz_v1"
    assert mf.meta.mode is MeasurementMode.SINGLE_SWEEP
    assert mf.meta.status.state is MeasurementState.UNKNOWN
    s = mf.meta.sweeps[0]
    f = s.get("generator", "frequency")
    assert f.value == pytest.approx(200040.2)
    assert f.source is Source.LEGACY
    assert f.raw == "200040.20000000004"
    assert s.get("osa", "video_bandwidth").to("Hz") == 1000.0
    assert s.get("osa", "video_bandwidth").raw == "1KHZ"
    assert s.get("generator", "pulse_width").to("s") == pytest.approx(40e-9)
    assert s.get("osa", "sampling_points").value == 1001
    assert s.get("manual", "supply_voltage").value == 12.0
    assert s.note is None  # automatic "Sweep 1" note is dropped
    assert mf.meta.instrument("osa").label == "Anritsu MS9740A"
    fl = mf.meta.setup["fiber_length"]
    assert (fl.value, fl.unit, fl.approximate) == (10000.0, "m", True)
    assert mf.meta.legacy["original_metadata"]["integration"] == "1KHZ"


def test_multi_sweep_param_scan(tmp_path: Path) -> None:
    metas = [legacy_sweep_meta(i + 1, voltage=v) for i, v in enumerate(["12.0", "16.0", "20.0"])]
    mf = open_measurement(write_legacy_npz(tmp_path, "0008_ParamScan_193501", metas))
    assert mf.meta.mode is MeasurementMode.PARAMETER_SCAN
    assert mf.n_sweeps == 3
    volts = [s.get("manual", "supply_voltage").value for s in mf.meta.sweeps]
    assert volts == [12.0, 16.0, 20.0]
    assert mf.meta.plan["varied_parameters"] == ["manual.supply_voltage"]
    assert mf.meta.started < mf.meta.finished


def test_default_channel_roles_and_recorded_channels(tmp_path: Path) -> None:
    mf = open_measurement(write_legacy_npz(tmp_path, "0010_Spectra_183111", [legacy_sweep_meta(1)]))
    roles = {c.channel: c.role for c in mf.meta.channels}
    assert roles["CH2"] is ChannelRole.ELECTRICAL_PULSE
    assert roles["CH3"] is ChannelRole.OPTICAL_PULSE
    assert "Channel names are empty" in notes_text(mf)
    _ = mf.scope  # loading the arrays checks which channels contain data
    recorded = {c.channel: c.recorded for c in mf.meta.channels}
    assert recorded == {"CH1": False, "CH2": True, "CH3": True, "CH4": False}


def test_channel_names_are_kept(tmp_path: Path) -> None:
    meta = legacy_sweep_meta(
        1, osc_ch_name="{1: 'Ch 1', 2: 'Electric pulse', 3: 'Optical pulse', 4: 'Ch 4'}"
    )
    mf = open_measurement(write_legacy_npz(tmp_path, "0010_Spectra_183111", [meta]))
    assert [c.name for c in mf.meta.channels] == ["Ch 1", "Electric pulse", "Optical pulse", "Ch 4"]
    assert "Channel names are empty" not in notes_text(mf)


def test_missing_and_empty_frequency(tmp_path: Path) -> None:
    m1 = legacy_sweep_meta(1)
    del m1["frequency"]
    m2 = legacy_sweep_meta(2, frequency="")
    m3 = legacy_sweep_meta(3)
    mf = open_measurement(write_legacy_npz(tmp_path, "0001_ParamScan_120000", [m1, m2, m3]))
    statuses = [s.get("generator", "frequency").status for s in mf.meta.sweeps]
    assert statuses == [Status.MISSING, Status.MISSING, Status.OK]
    assert "frequency missing in 2 of 3" in notes_text(mf)


def test_old_pulse_width_key_and_km_quirk(tmp_path: Path) -> None:
    m = legacy_sweep_meta(1, fiberlen="~10000")
    del m["pulse width"]
    m["pulse_width"] = "45.0"
    m["param_units"]["fiberlen"] = "km"  # wrong unit written by an old version
    mf = open_measurement(write_legacy_npz(tmp_path, "0001_Spectra_120000", [m]))
    s = mf.meta.sweeps[0]
    assert s.get("generator", "pulse_width").value == 45.0
    fl = s.get("setup", "fiber_length")
    assert (fl.value, fl.unit) == (10000.0, "m")
    m2 = legacy_sweep_meta(1, fiberlen="~25.0")
    m2["param_units"]["fiberlen"] = "km"
    mf2 = open_measurement(write_legacy_npz(tmp_path, "0002_Spectra_120000", [m2]))
    assert mf2.meta.sweeps[0].get("setup", "fiber_length").to("m") == 25000.0


def test_timescan_is_multi_frequency_hop(tmp_path: Path) -> None:
    metas = [
        legacy_sweep_meta(
            1, frequency="200045.48", notes="TimeScan iteration 1, f1 = 200045.48 Hz"
        ),
        legacy_sweep_meta(2, frequency="200040.2", notes="TimeScan iteration 1, f2 = 200040.2 Hz"),
    ]
    mf = open_measurement(write_legacy_npz(tmp_path, "0001_TimeScan_120000", metas))
    assert mf.meta.mode is MeasurementMode.MULTI_FREQUENCY_HOP
    assert mf.meta.plan["frequencies_hz"] == [200045.48, 200040.2]
    assert mf.meta.sweeps[0].label == "round 1, f1"
    assert mf.meta.sweeps[0].note is None


def test_unknown_keys_are_kept(tmp_path: Path) -> None:
    m = legacy_sweep_meta(1, laser_temp="25.3 C", operator="Alice")
    mf = open_measurement(write_legacy_npz(tmp_path, "0001_Spectra_120000", [m]))
    legacy = mf.meta.sweeps[0].settings["legacy"]
    assert legacy["laser_temp"].value == 25.3
    assert legacy["operator"].value == "Alice"


def test_metadata_from_json_fallback(tmp_path: Path) -> None:
    path = write_legacy_npz(
        tmp_path, "0010_Spectra_183111", [legacy_sweep_meta(1)], metadata_in_npz=False
    )
    mf = open_measurement(path)
    assert mf.meta.legacy["metadata_source"] == "json"
    assert "Metadata read from the .json" in notes_text(mf)


def test_no_metadata_at_all(tmp_path: Path) -> None:
    path = write_legacy_npz(
        tmp_path,
        "0010_Spectra_183111",
        [legacy_sweep_meta(1)],
        metadata_in_npz=False,
        json_sidecar=False,
    )
    mf = open_measurement(path)
    assert "No metadata found" in notes_text(mf)
    assert mf.meta.sweeps[0].get("generator", "frequency").status is Status.MISSING


def test_peaks_array_and_frequency_scan(tmp_path: Path) -> None:
    freqs = [3999.6, 3999.61, 3999.639999999999]
    metas = [legacy_sweep_meta(i + 1, frequency=repr(f)) for i, f in enumerate(freqs)]
    peaks = np.array([[f, -50.0, 1550.0] for f in freqs])
    mf = open_measurement(write_legacy_npz(tmp_path, "0002_FreqScan_120000", metas, peaks=peaks))
    assert mf.meta.mode is MeasurementMode.FREQUENCY_SCAN
    assert np.array_equal(mf.peaks[:, 0], freqs)


def test_round_trip_legacy_to_v2(tmp_path: Path) -> None:
    src = write_legacy_npz(
        tmp_path, "0008_ParamScan_193501", [legacy_sweep_meta(i + 1) for i in range(2)]
    )
    mf = open_measurement(src)
    out = save_measurement(mf.to_measurement(), tmp_path / "converted")
    back = open_measurement(out)
    assert back.format == "v2"
    assert back.meta.legacy["format"] == "npz_v1"
    assert back.meta.sweeps[1].get("generator", "frequency").raw == "200040.20000000004"
    assert np.array_equal(back.spectra, mf.spectra)


def test_old_npy_spectrum(tmp_path: Path) -> None:
    spec = spectrum()
    spec[:, 2] *= 1e6  # old files stored nW or µW in the third column
    np.save(tmp_path / "Spektrum_0001_142531.npy", spec)
    (tmp_path / "Spektrum_0001_142531.json").write_text(
        json.dumps(legacy_sweep_meta(1, frequency="")), encoding="utf-8"
    )
    mf = open_measurement(tmp_path / "Spektrum_0001_142531.npy")
    assert mf.format == "npy_v1"
    assert mf.meta.mode is MeasurementMode.SINGLE_SWEEP
    assert np.allclose(mf.spectra[0, :, 2], 10 ** (spec[:, 1] / 10))
    assert mf.meta.sweeps[0].get("generator", "frequency").status is Status.MISSING


def test_npy_without_json_and_non_spectrum(tmp_path: Path) -> None:
    np.save(tmp_path / "0001_142531.npy", spectrum())
    mf = open_measurement(tmp_path / "0001_142531.npy")
    assert "No .json" in notes_text(mf)
    np.save(tmp_path / "peaks.npy", np.zeros((5, 3)))
    with pytest.raises(NotAMeasurementError):
        open_measurement(tmp_path / "peaks.npy")


def test_bad_array_shape_is_reported(tmp_path: Path) -> None:
    np.savez_compressed(
        tmp_path / "0001_Spectra_120000.npz",
        spectra=np.zeros((1, 10, 1)),
        metadata=json.dumps(legacy_sweep_meta(1)),
    )
    mf = open_measurement(tmp_path / "0001_Spectra_120000.npz")
    assert not mf.has("spectra")
    assert "'spectra' has shape" in notes_text(mf)


def test_normal_mode_refuses_old_files(tmp_path: Path) -> None:
    from frsuite.io import LegacyFormatError, legacy_mode, set_legacy_mode

    path = write_legacy_npz(tmp_path, "0010_Spectra_183111", [legacy_sweep_meta(1)])
    assert legacy_mode()
    set_legacy_mode(False)
    try:
        with pytest.raises(LegacyFormatError, match="--legacy"):
            open_measurement(path)
    finally:
        set_legacy_mode(True)
    assert open_measurement(path).format == "npz_v1"
