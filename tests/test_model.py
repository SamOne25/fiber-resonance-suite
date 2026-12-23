"""Tests for the metadata model (schema version 2)."""

from __future__ import annotations

import json
from datetime import datetime

import numpy as np
import pytest

from frsuite.core.model import (
    SCHEMA_VERSION,
    ChannelInfo,
    ChannelRole,
    InstrumentInfo,
    Measurement,
    MeasurementMeta,
    MeasurementMode,
    MeasurementState,
    Quantity,
    SchemaError,
    Source,
    Status,
    SweepRecord,
)


def make_meta(n: int = 2) -> MeasurementMeta:
    meta = MeasurementMeta(
        mode=MeasurementMode.FREQUENCY_SCAN,
        started=datetime(2026, 12, 6, 15, 0, 0),
        finished=datetime(2026, 12, 6, 15, 3, 30),
        plan={"frequencies_hz": [2000.3, 2000.4]},
        instruments=[
            InstrumentInfo.from_idn(
                "osa", "ANRITSU,MS9740A,6200000000,1.00", label="Anritsu MS9740A"
            )
        ],
        channels=[
            ChannelInfo("CH2", "Electric pulse", ChannelRole.ELECTRICAL_PULSE, True),
            ChannelInfo("CH3", "Optical pulse", ChannelRole.OPTICAL_PULSE, True),
        ],
        setup={"fiber_length": Quantity(50.0, "km", Source.MANUAL, Status.MANUAL)},
        notes="test",
        tags=["fbg1"],
    )
    for i in range(n):
        s = SweepRecord(index=i, started=datetime(2026, 12, 6, 15, 0, i))
        s.set("generator", "frequency", Quantity(2000.3 + 0.1 * i, "Hz", Source.READBACK))
        s.set("osa", "smoothing", Quantity("OFF", "", Source.READBACK))
        s.set(
            "scope",
            "trigger_offset",
            Quantity(None, "s", Source.READBACK, Status.NOT_SUPPORTED, "not in profile"),
        )
        meta.sweeps.append(s)
    return meta


def test_quantity_conversion_and_ok() -> None:
    q = Quantity(50.0, "ns", Source.READBACK)
    assert q.to("s") == pytest.approx(5e-8)
    assert q.ok
    missing = Quantity.missing("Hz", "absent")
    assert not missing.ok
    assert missing.to("Hz") is None
    assert Quantity(float("nan"), "V").status is Status.MISSING
    with pytest.raises(TypeError):
        Quantity("OFF").to("Hz")


def test_quantity_round_trip() -> None:
    q = Quantity(1.0, "KHZ", Source.LEGACY, raw="1KHZ", approximate=True, setpoint=1.0)
    assert q.unit == "kHz"
    assert Quantity.from_dict(q.to_dict()) == q
    with pytest.raises(SchemaError):
        Quantity.from_dict({"unit": "Hz"})
    with pytest.raises(SchemaError):
        Quantity.from_dict({"value": 1, "status": "bogus"})


def test_idn_parsing() -> None:
    info = InstrumentInfo.from_idn("generator", "Agilent Technologies,33522B,MY52400000,3.05")
    assert info.vendor == "Agilent Technologies"
    assert info.model == "33522B"
    assert info.serial == "MY52400000"
    assert info.firmware == "3.05"


def test_meta_round_trip_through_json() -> None:
    meta = make_meta()
    text = json.dumps(meta.to_dict())
    back = MeasurementMeta.from_dict(json.loads(text))
    assert back.to_dict() == meta.to_dict()
    assert back.duration_s == pytest.approx(210.0)
    assert back.channel_for_role(ChannelRole.OPTICAL_PULSE).channel == "CH3"
    assert back.instrument("osa").model == "MS9740A"
    assert back.sweeps[1].get("generator", "frequency").value == pytest.approx(2000.4)


def test_meta_schema_checks() -> None:
    data = make_meta().to_dict()
    assert data["schema_version"] == SCHEMA_VERSION
    with pytest.raises(SchemaError, match="schema version"):
        MeasurementMeta.from_dict({**data, "schema_version": 99})
    MeasurementMeta.from_dict({**data, "schema": "fbgsuite.measurement"})  # former name
    with pytest.raises(SchemaError, match="Not Fiber Resonance Suite"):
        MeasurementMeta.from_dict({"individual_sweeps": []})
    bad = json.loads(json.dumps(data))
    bad["measurement"]["mode"] = "timescan"
    with pytest.raises(SchemaError, match="mode"):
        MeasurementMeta.from_dict(bad)


def test_annotations_do_not_touch_data() -> None:
    meta = make_meta()
    before = [s.to_dict() for s in meta.sweeps]
    meta.add_annotation("grating 3 was loose")
    assert meta.annotations[-1]["text"] == "grating 3 was loose"
    assert [s.to_dict() for s in meta.sweeps] == before


def test_measurement_validate() -> None:
    meta = make_meta(2)
    m = Measurement(meta, spectra=np.zeros((2, 10, 3)), scope=np.zeros((2, 20, 5)))
    assert m.validate() == []
    assert m.n_sweeps == 2
    m.peaks = np.zeros((3, 3))
    assert any("peaks" in p for p in m.validate())
    m.peaks = None
    m.spectra = np.zeros((2, 10, 2))
    assert any("columns" in p for p in m.validate())


def test_legacy_mode_names() -> None:
    assert MeasurementMode.from_legacy_name("TimeScan") is MeasurementMode.MULTI_FREQUENCY_HOP
    assert MeasurementMode.from_legacy_name("Spectra") is MeasurementMode.SINGLE_SWEEP
    assert MeasurementMode.from_legacy_name("Singlesweep") is MeasurementMode.SINGLE_SWEEP
    assert MeasurementMode.from_legacy_name("FreqScan") is MeasurementMode.FREQUENCY_SCAN
    assert MeasurementMode.from_legacy_name("whatever") is MeasurementMode.UNKNOWN
    assert MeasurementState("recovered") is MeasurementState.RECOVERED
