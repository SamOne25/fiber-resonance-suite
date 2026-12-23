"""Adaptive frequency scan and sequences with simulated instruments."""

from __future__ import annotations

import json
import threading
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest

from frsuite.acquisition import (
    AdaptiveScanPlan,
    Engine,
    EngineConfig,
    FrequencyScanPlan,
    HopPlan,
    InstrumentSet,
    LivePlan,
    PlanError,
    SingleSweepPlan,
    demo_instruments,
    find_interrupted,
)
from frsuite.acquisition.events import Event, LogMessage, SweepAcquired
from frsuite.acquisition.plan import _find_peaks, find_windows, plan_from_dict, pulse_window_hz
from frsuite.acquisition.sequence import (
    BlockStarted,
    MeasureBlock,
    Sequence,
    SequenceFinished,
    SequenceRunner,
    SettingsBlock,
    WaitBlock,
    WaitUntilBlock,
)
from frsuite.core.model import MeasurementMode, MeasurementState
from frsuite.instruments.simulation import SimLab
from frsuite.io.files import open_measurement

OSA = {"osa": {"center_wavelength": 1550.1, "span": 2.0, "sampling_points": 501}}


@pytest.fixture
def lab() -> SimLab:
    return SimLab(seed=2)


@pytest.fixture
def inst(lab: SimLab) -> InstrumentSet:
    return demo_instruments(lab)


@pytest.fixture
def config(tmp_path: Path) -> EngineConfig:
    return EngineConfig(base_dir=tmp_path, settle_after_frequency_s=0.0, demo=True)


def f_res(lab: SimLab) -> float:
    return round(100 * lab.gratings[1].f0_hz, 6)


def sim(inst: InstrumentSet, role: str) -> Any:
    return inst.get(role).transport.device  # type: ignore[union-attr]


def adaptive(lab: SimLab, **kwargs: Any) -> AdaptiveScanPlan:
    f0 = f_res(lab)
    values: dict[str, Any] = {"fine_step_hz": 5.0} | kwargs
    return AdaptiveScanPlan(f0 - 200, f0 + 200, 20, OSA, **values)


class Crash(BaseException):
    """Simulates a hard end of the program."""


def crash_after(inst: InstrumentSet, sweeps: int) -> None:
    osa = sim(inst, "osa")
    original = osa._write
    started = []

    def write(head: str, arg: str) -> None:
        if head == "SSI":
            started.append(head)
            if len(started) > sweeps:
                raise Crash
        original(head, arg)

    osa._write = write


# ---------------------------------------------------------------- adaptive scan
def test_find_windows() -> None:
    f = [0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0]
    level: list[float | None] = [-60, -60, -20, -25, -60, None, -61, -60, -60, -30]
    windows, limit = find_windows(f, level, 6, 0.5)
    assert limit == pytest.approx(-54)
    assert windows == [(1.5, 3.5), (8.5, 9.0)]  # joined, and cut at the edge of the scan
    assert find_windows(f, [None] * 10, 6, 1) == ([], None)
    assert find_windows(f, [-60.0] * 10, 6, 1)[0] == []


def test_adaptive_scan_measures_finely_only_at_the_resonance(
    inst: InstrumentSet, lab: SimLab, config: EngineConfig
) -> None:
    events: list[Event] = []
    plan = adaptive(lab)
    result = Engine(inst, config, on_event=events.append).run(plan)
    assert result.state is MeasurementState.COMPLETE
    meta = open_measurement(result.path).meta
    assert meta.mode is MeasurementMode.FREQUENCY_SCAN
    f0 = f_res(lab)
    freqs = [s.settings["generator"]["frequency"].value for s in meta.sweeps]
    coarse, fine = freqs[:21], freqs[21:]
    assert coarse == pytest.approx([f0 - 200 + 20 * k for k in range(21)])
    assert fine
    assert len(freqs) < 81  # fewer than a complete scan with the fine step
    assert min(abs(f - f0) for f in fine) <= 5
    assert len(set(freqs)) == len(freqs)  # nothing twice
    windows = meta.plan["adaptive"]["windows_hz"]
    assert all(any(a <= f <= b for a, b in windows) for f in fine)
    assert meta.status.sweeps_planned == len(freqs)
    assert any(isinstance(e, LogMessage) and "window(s) found" in e.message for e in events)


def test_adaptive_scan_without_window(
    inst: InstrumentSet, lab: SimLab, config: EngineConfig
) -> None:
    plan = adaptive(lab, threshold_db=200.0)
    result = Engine(inst, config).run(plan)
    assert result.state is MeasurementState.COMPLETE
    assert result.sweeps == 21
    assert "no lasing window" in (plan.summary() or "")


def test_adaptive_scan_is_resumed(inst: InstrumentSet, lab: SimLab, config: EngineConfig) -> None:
    whole = Engine(inst, config).run(adaptive(lab))
    planned = open_measurement(whole.path).meta.plan["frequencies_hz"]

    for done in (5, 24):  # in the coarse and in the fine pass
        fresh = demo_instruments(SimLab(seed=2))
        crash_after(fresh, done)
        with pytest.raises(Crash):
            Engine(fresh, config).run(adaptive(lab))
        (item,) = find_interrupted(config.base_dir)
        assert item.sweeps_done == done
        result = Engine(inst, config).run(resume=item.folder)
        assert result.state is MeasurementState.COMPLETE
        meta = open_measurement(result.path).meta
        assert meta.plan["frequencies_hz"] == planned
        assert len(meta.sweeps) == len(planned)


def search(lab: SimLab, **kwargs: Any) -> AdaptiveScanPlan:
    values: dict[str, Any] = {
        "fine_step_hz": 2.0,
        "passes": 2,
        "pulse_start_s": 450e-9,
        "pulse_end_s": 45e-9,
    } | kwargs
    f0 = f_res(lab)
    return AdaptiveScanPlan(f0 - 1000, f0 + 1000, 100, OSA, **values)


def test_fbg_search_shortens_the_pulse(
    inst: InstrumentSet, lab: SimLab, config: EngineConfig
) -> None:
    events: list[Event] = []
    plan = search(lab)
    result = Engine(inst, config, on_event=events.append).run(plan)
    assert result.state is MeasurementState.COMPLETE
    meta = open_measurement(result.path).meta
    pulses = [round(s.settings["generator"]["pulse_width"].to("ns"), 1) for s in meta.sweeps]
    assert list(dict.fromkeys(pulses)) == [450.0, 142.3, 45.0]
    assert pulses == sorted(pulses, reverse=True)
    assert result.sweeps < 150  # a complete scan with the fine step: 1001 sweeps
    # every pass is narrower than the one before
    widths = [sum(b - a for a, b in w) for w in plan.windows]
    assert widths[0] > widths[1] > widths[2]
    assert plan.found is not None
    best = max(plan.found, key=lambda p: p.peak_dbm)
    assert best.frequency_hz == pytest.approx(f_res(lab), abs=2)
    assert best.wavelength_nm == pytest.approx(1550.1, abs=0.05)
    stored = meta.plan["adaptive"]
    assert len(stored["results"]) == 3
    assert stored["found"][0]["frequency_hz"] == plan.found[0].frequency_hz
    texts = [e.message for e in events if isinstance(e, LogMessage) and e.level == "notice"]
    assert len(texts) == 3  # after the first and second pass, and the result
    assert "peak(s) found" in texts[-1]
    assert (meta.sweeps[-1].note or "").startswith("pass 3")


def test_fbg_search_ends_when_nothing_lases(
    inst: InstrumentSet, lab: SimLab, config: EngineConfig
) -> None:
    device = sim(inst, "generator")
    original = device._write

    def write(head: str, arg: str) -> None:
        original(head, arg)
        if "WIDT" in head and float(arg) < 100e-9:
            lab.supply_voltage_v = 0.0  # the short pulse is too weak

    device._write = write
    plan = search(lab)
    result = Engine(inst, config).run(plan)
    assert result.state is MeasurementState.COMPLETE
    assert plan.windows[2] == []
    assert plan.found
    assert "Pass 3, 45 ns pulse no longer lased" in (plan.summary() or "")


def test_fbg_search_is_resumed_with_the_right_pulse(
    lab: SimLab, inst: InstrumentSet, config: EngineConfig
) -> None:
    whole = search(lab)
    Engine(inst, config).run(whole)
    crash_after(inst, 21 + 4)  # in the second pass
    with pytest.raises(Crash):
        Engine(inst, config).run(search(lab))
    (item,) = find_interrupted(config.base_dir)
    result = Engine(demo_instruments(SimLab(seed=2)), config).run(resume=item.folder)
    meta = open_measurement(result.path).meta
    pulses = [round(s.settings["generator"]["pulse_width"].to("ns"), 1) for s in meta.sweeps]
    assert set(pulses[21:26]) == {142.3}
    assert meta.plan["frequencies_hz"] == whole.to_dict()["frequencies_hz"]


def test_two_lines_in_one_window_are_two_peaks() -> None:
    points = [
        (1.0, -30.0, 1545.0),
        (2.0, -20.0, 1545.01),
        (3.0, -25.0, 1550.0),
        (4.0, -60.0, 1549.0),
    ]
    a, b = _find_peaks(points, [(0.0, 5.0)], -50.0)
    assert (a.frequency_hz, a.from_hz, a.to_hz) == (2.0, 1.0, 2.0)
    assert (b.frequency_hz, b.wavelength_nm) == (3.0, 1550.0)


def test_fbg_search_problems_and_dict(lab: SimLab) -> None:
    assert search(lab, pulse_end_s=None).validate()
    assert search(lab, pulse_end_s=900e-9).validate()
    assert search(lab, pulse_start_s=6e-6).validate()  # longer than the period
    assert search(lab, passes=0).validate()
    plan = search(lab)
    again = plan_from_dict(json.loads(json.dumps(plan.to_dict())))
    assert again == plan
    assert pulse_window_hz(200032.0, 45e-9, 2000.32) == pytest.approx(18.0, abs=0.1)


def test_adaptive_plan_problems_and_dict(lab: SimLab) -> None:
    assert adaptive(lab, fine_step_hz=20.0).validate()
    assert adaptive(lab, threshold_db=0.0).validate()
    assert AdaptiveScanPlan(1000, 1001, 1, fine_step_hz=0.1).validate()
    plan = adaptive(lab, margin_steps=2.0)
    again = plan_from_dict(json.loads(json.dumps(plan.to_dict())))
    assert isinstance(again, AdaptiveScanPlan)
    assert again.margin_steps == 2.0
    assert again.frequencies_hz == plan.frequencies_hz


# ---------------------------------------------------------------- sequence
def scan(lab: SimLab, **kwargs: Any) -> MeasureBlock:
    f0 = f_res(lab)
    return MeasureBlock(FrequencyScanPlan(f0 - 5, f0 + 5, 5, OSA), **kwargs)


def test_sequence_runs_all_blocks_in_order(
    inst: InstrumentSet, lab: SimLab, config: EngineConfig
) -> None:
    seq = Sequence(
        "night",
        [
            scan(lab, label="before heating", repeats=2),
            WaitBlock(0.0),
            MeasureBlock(SingleSweepPlan(OSA, repeats=2)),
            SettingsBlock({"generator": {"output": False, "pulse_width": (90, "ns")}}),
        ],
        rounds=2,
    )
    events: list[Event] = []
    result = SequenceRunner(inst, config, on_event=events.append).run(seq)
    assert result.state is MeasurementState.COMPLETE
    assert len(result.files) == 6
    assert result.sweeps == 2 * (2 * 3 + 2)
    order = [(e.round, e.index, e.repeat) for e in events if isinstance(e, BlockStarted)]
    assert order == [(r, *k) for r in (0, 1) for k in ((0, 0), (0, 1), (1, 0), (2, 0), (3, 0))]
    assert sum(isinstance(e, SequenceFinished) for e in events) == 1
    meta = open_measurement(result.files[0]).meta
    assert meta.notes == "before heating"
    assert {"sequence", "night"} <= set(meta.tags)
    gen = inst.get("generator")
    assert gen is not None
    assert not gen.get("get_output").value


def test_sequence_starts_at_a_block(inst: InstrumentSet, lab: SimLab, config: EngineConfig) -> None:
    seq = Sequence(blocks=[scan(lab), MeasureBlock(SingleSweepPlan(OSA))], rounds=2)
    result = SequenceRunner(inst, config).run(seq, first=1)
    modes = [open_measurement(p).meta.mode for p in result.files]
    assert modes == [
        MeasurementMode.SINGLE_SWEEP,
        MeasurementMode.FREQUENCY_SCAN,
        MeasurementMode.SINGLE_SWEEP,
    ]


def test_failed_settings_end_the_sequence(
    inst: InstrumentSet, lab: SimLab, config: EngineConfig
) -> None:
    sim(inst, "generator").ignored.add("SOUR1:FREQ")
    seq = Sequence(
        blocks=[SettingsBlock({"generator": {"frequency": 1000.0}}), scan(lab)], unattended=True
    )
    result = SequenceRunner(inst, config, retry_pause_s=0.0).run(seq)
    assert result.state is not MeasurementState.COMPLETE
    assert result.files == []
    assert "set_frequency" in (result.reason or "")


def test_unattended_sequence_ends_after_two_failed_measurements(
    inst: InstrumentSet, lab: SimLab, config: EngineConfig
) -> None:
    device = sim(inst, "generator")
    device.write("SOUR1:FREQ 1000")
    device.ignored.add("SOUR1:FREQ")  # every step fails
    seq = Sequence(blocks=[scan(lab, repeats=5)], unattended=True)
    result = SequenceRunner(inst, config, retry_pause_s=0.0).run(seq)
    assert result.state is MeasurementState.ABORTED
    assert result.failed_blocks == 2
    assert "in a row failed" in (result.reason or "")


def test_unattended_sequence_survives_one_error(
    inst: InstrumentSet, lab: SimLab, config: EngineConfig
) -> None:
    device = sim(inst, "generator")
    device.write("SOUR1:FREQ 1000")
    device.ignored.add("SOUR1:FREQ")

    def repair(ev: Event) -> None:
        if isinstance(ev, BlockStarted) and ev.index == 1:
            device.ignored.clear()

    seq = Sequence(blocks=[scan(lab), scan(lab)], unattended=True)
    result = SequenceRunner(inst, config, on_event=repair, retry_pause_s=0.0).run(seq)
    assert result.state is MeasurementState.COMPLETE
    assert result.failed_blocks == 1
    assert open_measurement(result.files[-1]).meta.status.state is MeasurementState.COMPLETE


def test_stop_ends_the_waiting_block(inst: InstrumentSet, config: EngineConfig) -> None:
    waiting = threading.Event()
    seq = Sequence(blocks=[WaitBlock(3600.0), MeasureBlock(SingleSweepPlan(OSA))])
    runner = SequenceRunner(inst, config, on_event=lambda _e: waiting.set())
    runner.start(seq)
    assert waiting.wait(5)
    runner.stop()
    result = runner.wait(5)
    assert result is not None
    assert result.state is MeasurementState.ABORTED
    assert result.files == []


def test_stop_saves_the_running_measurement(
    inst: InstrumentSet, lab: SimLab, config: EngineConfig
) -> None:
    runner = SequenceRunner(inst, config)
    count = 0

    def stop(ev: Event) -> None:
        nonlocal count
        count += isinstance(ev, SweepAcquired)
        if count == 2:
            runner.stop()

    runner._on_event = stop
    result = runner.run(Sequence(blocks=[scan(lab), scan(lab)]))
    assert result.state is MeasurementState.ABORTED
    assert len(result.files) == 1
    assert len(open_measurement(result.files[0]).meta.sweeps) == 2


def test_wait_until_uses_the_next_day() -> None:
    now = datetime(2026, 12, 21, 22, 30)
    assert WaitUntilBlock(23, 0).seconds_from(now) == 1800
    assert WaitUntilBlock(22, 0).seconds_from(now) == 23.5 * 3600


def test_sequence_problems_and_file(lab: SimLab) -> None:
    bad = Sequence(
        blocks=[
            MeasureBlock(LivePlan(OSA)),
            MeasureBlock(HopPlan([1000.0, 2000.0], [0, 1], rounds=None)),
            SettingsBlock({}),
            WaitUntilBlock(25, 0),
        ]
    )
    assert len(bad.validate()) == 4
    with pytest.raises(PlanError):
        bad.check()
    assert Sequence().validate()
    seq = Sequence(
        "x",
        [
            MeasureBlock(adaptive(lab), "a", 3, {"area": {"start": "1"}}),
            SettingsBlock({"generator": {"output": False}}, "off"),
            WaitBlock(5.0),
            WaitUntilBlock(6, 30),
        ],
        rounds=4,
        unattended=True,
    )
    data = json.loads(json.dumps(seq.to_dict()))
    assert Sequence.from_dict(data).to_dict() == data
