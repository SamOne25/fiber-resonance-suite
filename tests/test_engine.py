"""Tests for the measurement engine with simulated instruments (stage 4)."""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from frsuite.acquisition import (
    AutoInteraction,
    Engine,
    EngineConfig,
    ErrorDecision,
    FrequencyScanPlan,
    HopPlan,
    InstrumentSet,
    LivePlan,
    ParameterScanPlan,
    ParamRow,
    PlanError,
    SingleSweepPlan,
    channels_from_roles,
    demo_instruments,
    find_interrupted,
    rescue,
)
from frsuite.acquisition.events import (
    EngineState,
    Event,
    Progress,
    StateChanged,
    SweepAcquired,
)
from frsuite.core.model import MeasurementMode, MeasurementState, Source, Status
from frsuite.instruments.simulation import SimLab
from frsuite.io.files import open_measurement
from frsuite.io.journal import PARTIAL_SUFFIX

OSA = {"center_wavelength": 1550.1, "span": 2.0, "resolution": 0.03}


class Crash(BaseException):
    """Simulates a hard end of the program (power loss)."""


@pytest.fixture
def lab() -> SimLab:
    return SimLab(seed=2)


@pytest.fixture
def inst(lab: SimLab) -> InstrumentSet:
    return demo_instruments(lab)


def config(tmp_path: Path, **kwargs: Any) -> EngineConfig:
    defaults: dict[str, Any] = {
        "base_dir": tmp_path,
        "settle_after_frequency_s": 0.0,
        "scope_channels": channels_from_roles({"CH2": "electrical_pulse", "CH3": "optical_pulse"}),
        "demo": True,
    }
    defaults.update(kwargs)
    return EngineConfig(**defaults)


def f_res(lab: SimLab) -> float:
    return round(100 * lab.gratings[1].f0_hz, 6)


def sim(inst: InstrumentSet, role: str) -> Any:
    return inst.get(role).transport.device  # type: ignore[union-attr]


# ---------------------------------------------------------------- complete measurements
def test_frequency_scan_writes_complete_file(
    inst: InstrumentSet, lab: SimLab, tmp_path: Path
) -> None:
    events: list[Event] = []
    engine = Engine(inst, config(tmp_path), on_event=events.append)
    f0 = f_res(lab)
    result = engine.run(FrequencyScanPlan(f0 - 10, f0 + 10, 5, {"osa": OSA}))
    assert result.state is MeasurementState.COMPLETE
    assert result.sweeps == 5
    assert result.path is not None
    assert result.path.name.startswith("DEMO_0001_FreqScan_")
    assert not list(tmp_path.rglob(f"*{PARTIAL_SUFFIX}"))  # journal merged and removed
    m = open_measurement(result.path)
    meta = m.meta
    assert meta.mode is MeasurementMode.FREQUENCY_SCAN
    assert meta.status.state is MeasurementState.COMPLETE
    assert meta.status.sweeps_planned == 5
    assert meta.demo
    assert [i.role for i in meta.instruments] == ["osa", "generator", "scope", "manual"]
    assert meta.plan["frequencies_hz"] == [f0 - 10, f0 - 5, f0, f0 + 5, f0 + 10]
    assert m.spectra is not None
    assert m.spectra.shape == (5, 1001, 3)
    assert m.scope is not None
    assert m.scope.shape == (5, 5000, 5)
    assert np.isnan(m.scope[:, :, 1]).all()  # CH1 not recorded
    sweep = meta.sweeps[2]
    freq = sweep.settings["generator"]["frequency"]
    assert freq.value == pytest.approx(f0)
    assert freq.source is Source.READBACK
    assert sweep.settings["osa"]["resolution"].value == pytest.approx(0.03)
    assert sweep.settings["osa"]["video_bandwidth"].status is Status.OK
    assert "channel_scale_CH3" in sweep.settings["scope"]
    assert sweep.settings["timing"]["settle_after_frequency"].value == 0.0
    peaks = [s.results["peak_power_raw"].value for s in meta.sweeps]
    assert int(np.argmax(peaks)) == 2  # resonance in the middle
    assert sweep.results["peak_wavelength_raw"].value == pytest.approx(1550.1, abs=0.01)
    states = [e.state for e in events if isinstance(e, StateChanged)]
    assert states == [EngineState.RUNNING, EngineState.FINISHED]
    progress = [e for e in events if isinstance(e, Progress)]
    assert [p.done for p in progress] == [1, 2, 3, 4, 5]
    assert progress[-1].remaining_s == 0
    assert sum(isinstance(e, SweepAcquired) and e.saved for e in events) == 5


def test_settings_are_sent_in_order(inst: InstrumentSet, tmp_path: Path) -> None:
    engine = Engine(inst, config(tmp_path))
    engine.run(
        SingleSweepPlan(
            {"osa": {"span": 1.0, "sampling_points": 2001, "center_wavelength": 1550.0}}
        )
    )
    history = [c for c in sim(inst, "osa").history if c.split()[0] in ("CNT", "MPT", "SPN")]
    assert history == ["CNT 1550.000", "MPT 2001", "SPN 1"]  # points before span


def test_parameter_scan_with_manual_voltage(
    inst: InstrumentSet, lab: SimLab, tmp_path: Path
) -> None:
    plan = ParameterScanPlan(
        ["osa.resolution", "generator.frequency", "manual.supply_voltage"],
        [
            ParamRow(
                {
                    "osa.resolution": 0.03,
                    "generator.frequency": f_res(lab),
                    "manual.supply_voltage": 8,
                },
                note="below",
            ),
            ParamRow({"manual.supply_voltage": None}),
            ParamRow({"manual.supply_voltage": None}),
            ParamRow({"manual.supply_voltage": 20}),
        ],
    )
    ia = AutoInteraction(manual_values={"supply_voltage": [16.0, None]})
    result = Engine(inst, config(tmp_path), interaction=ia).run(plan)
    assert ia.asked == [
        "set supply_voltage=8 V",
        "changed supply_voltage?",
        "changed supply_voltage?",
        "set supply_voltage=20 V",
    ]
    m = open_measurement(result.path)  # type: ignore[arg-type]
    voltages = [s.settings["manual"]["supply_voltage"] for s in m.meta.sweeps]
    assert [v.value for v in voltages] == [8, 16, 16, 20]
    assert all(v.source is Source.MANUAL and v.unit == "V" for v in voltages)
    assert m.meta.sweeps[0].note == "below"
    peaks = [s.results["peak_power_raw"].value for s in m.meta.sweeps]
    assert peaks[0] < -50  # below the lasing threshold of the simulated setup
    assert peaks[3] > peaks[1] > peaks[0]


def test_hop_with_free_order_and_round_question(
    inst: InstrumentSet, lab: SimLab, tmp_path: Path
) -> None:
    f = [f_res(lab) - 30, f_res(lab)]
    ia = AutoInteraction(rounds_to_continue=2)
    plan = HopPlan(f, sequence=[0, 1, 1], rounds=None, ask_after_round=True)
    result = Engine(inst, config(tmp_path), interaction=ia).run(plan)
    assert result.state is MeasurementState.COMPLETE
    assert result.reason == "stopped after round 2"
    assert result.sweeps == 6
    m = open_measurement(result.path)  # type: ignore[arg-type]
    assert [s.label for s in m.meta.sweeps] == ["hop A", "hop B", "hop B"] * 2
    assert m.meta.plan["sequence"] == [0, 1, 1]
    assert m.meta.status.sweeps_planned is None


def test_live_mode_saves_nothing(inst: InstrumentSet, tmp_path: Path) -> None:
    engine = Engine(inst, config(tmp_path))
    acquired: list[SweepAcquired] = []

    def on_event(e: Event) -> None:
        if isinstance(e, SweepAcquired):
            acquired.append(e)
            if len(acquired) == 3:
                engine.stop()

    engine._on_event = on_event
    result = engine.run(LivePlan({"osa": OSA}))
    assert result.state is MeasurementState.COMPLETE
    assert result.path is None
    assert len(acquired) == 3
    assert not any(e.saved for e in acquired)
    assert not any(tmp_path.iterdir())


def test_memory_store_when_crash_safe_saving_is_off(inst: InstrumentSet, tmp_path: Path) -> None:
    result = Engine(inst, config(tmp_path, crash_safe=False)).run(
        SingleSweepPlan({"osa": OSA}, repeats=2)
    )
    assert result.path is not None
    assert not list(tmp_path.rglob(f"*{PARTIAL_SUFFIX}"))
    m = open_measurement(result.path)
    assert m.n_sweeps == 2
    assert m.meta.status.state is MeasurementState.COMPLETE


def test_invalid_plan_is_rejected(inst: InstrumentSet, tmp_path: Path) -> None:
    with pytest.raises(PlanError):
        Engine(inst, config(tmp_path)).run(HopPlan([]))


# ---------------------------------------------------------------- control
def test_pause_resume_and_stop_from_other_thread(inst: InstrumentSet, tmp_path: Path) -> None:
    paused = threading.Event()
    states: list[EngineState] = []
    engine: Engine

    def on_event(e: Event) -> None:
        if isinstance(e, StateChanged):
            states.append(e.state)
            if e.state is EngineState.PAUSED:
                paused.set()
        if isinstance(e, Progress) and e.done == 2:
            engine.pause()

    engine = Engine(inst, config(tmp_path), on_event=on_event)
    engine.start(SingleSweepPlan({"osa": OSA}, repeats=50))
    assert paused.wait(10)
    assert engine.state is EngineState.PAUSED
    assert engine.store is not None
    assert engine.store.sweeps == 2
    engine.resume()
    engine.stop()
    result = engine.wait(10)
    assert result is not None
    assert result.state is MeasurementState.ABORTED
    assert result.reason == "stopped by the user"
    assert 2 <= result.sweeps < 50
    assert EngineState.PAUSED in states
    m = open_measurement(result.path)  # type: ignore[arg-type]
    assert m.meta.status.state is MeasurementState.ABORTED
    assert m.meta.status.sweeps_planned == 50


def test_stop_without_saving(inst: InstrumentSet, tmp_path: Path) -> None:
    ia = AutoInteraction(save=False)
    engine = Engine(inst, config(tmp_path), interaction=ia)
    engine._on_event = lambda e: engine.stop() if isinstance(e, Progress) else None
    result = engine.run(SingleSweepPlan({"osa": OSA}, repeats=5))
    assert ia.asked == ["save?"]
    assert result.path is None
    assert not list(tmp_path.rglob("*.npz"))
    assert not list(tmp_path.rglob(f"*{PARTIAL_SUFFIX}"))


def test_stop_interrupts_long_delay(inst: InstrumentSet, tmp_path: Path) -> None:
    plan = ParameterScanPlan(
        ["osa.span"], [ParamRow({"osa.span": 1.0}), ParamRow({}, delay_s=3600)]
    )
    engine = Engine(inst, config(tmp_path))
    first_sweep = threading.Event()
    engine._on_event = lambda e: first_sweep.set() if isinstance(e, Progress) else None
    engine.start(plan)
    # stop only once the first sweep is done (slow CI runners), i.e. during the long delay
    assert first_sweep.wait(30)
    threading.Timer(0.3, engine.stop).start()
    t0 = time.monotonic()
    result = engine.wait(10)
    assert time.monotonic() - t0 < 5
    assert result is not None
    assert result.sweeps == 1


# ---------------------------------------------------------------- errors
def test_error_retry_then_success(inst: InstrumentSet, tmp_path: Path) -> None:
    osa = sim(inst, "osa")
    original = osa._query
    calls = {"n": 0}

    def flaky(head: str, arg: str) -> str:
        if head == "DMA":
            calls["n"] += 1
            if calls["n"] == 2:
                from frsuite.instruments.transport import TransportTimeoutError

                raise TransportTimeoutError("simulated timeout")
        return original(head, arg)

    osa._query = flaky
    ia = AutoInteraction(on_error_decision=[ErrorDecision.RETRY])
    result = Engine(inst, config(tmp_path), interaction=ia).run(
        SingleSweepPlan({"osa": OSA}, repeats=3)
    )
    assert result.state is MeasurementState.COMPLETE
    assert result.sweeps == 3
    failure = ia.failures[0]
    assert failure.kind == "timeout"
    assert failure.instrument == "Anritsu MS9740A"
    assert failure.command == "DMA?"
    assert failure.step_index == 1


def test_error_skip_keeps_settings_for_next_step(
    inst: InstrumentSet, lab: SimLab, tmp_path: Path
) -> None:
    gen = sim(inst, "generator")
    original = gen._write

    def fail_once(head: str, arg: str) -> None:
        if head == "SOUR1:PULS:WIDT" and not getattr(fail_once, "done", False):
            fail_once.done = True  # type: ignore[attr-defined]
            from frsuite.instruments.transport import TransportError

            raise TransportError('-222,"Data out of range"')
        original(head, arg)

    gen._write = fail_once
    ia = AutoInteraction(on_error_decision=[ErrorDecision.SKIP])
    plan = FrequencyScanPlan(1000.0, 1002.0, 1.0, {"generator": {"pulse_width": 50e-9}})
    result = Engine(inst, config(tmp_path), interaction=ia).run(plan)
    assert result.skipped == [0]
    assert result.sweeps == 2
    assert lab.pulse_width_s == pytest.approx(50e-9)  # re-sent with the next step
    m = open_measurement(result.path)  # type: ignore[arg-type]
    assert [s.settings["generator"]["frequency"].value for s in m.meta.sweeps] == [1001.0, 1002.0]


def test_error_skip_always(inst: InstrumentSet, tmp_path: Path) -> None:
    sim(inst, "scope").unsupported.add("CURVE")
    ia = AutoInteraction(on_error_decision=[ErrorDecision.SKIP_ALWAYS])
    result = Engine(inst, config(tmp_path), interaction=ia).run(
        SingleSweepPlan({"osa": OSA}, repeats=3)
    )
    assert len(ia.failures) == 1
    assert result.skipped == [0, 1, 2]
    assert result.path is None  # nothing measured, nothing saved


def test_error_abort_saves_and_switches_generator_off(
    inst: InstrumentSet, lab: SimLab, tmp_path: Path
) -> None:
    calls = {"n": 0}
    osa = sim(inst, "osa")
    original = osa._write

    def fail_third_sweep(head: str, arg: str) -> None:
        if head == "SSI":
            calls["n"] += 1
            if calls["n"] == 3:
                from frsuite.instruments.transport import TransportError

                raise TransportError("connection lost")
        original(head, arg)

    osa._write = fail_third_sweep
    cfg = config(tmp_path, generator_off_after_abort=True)
    result = Engine(inst, cfg).run(FrequencyScanPlan(1000.0, 1004.0, 1.0))
    assert result.state is MeasurementState.ABORTED
    assert "connection lost" in (result.reason or "")
    assert result.sweeps == 2
    assert not lab.output_on
    assert osa.history[-1] == "SST"  # safe state of the OSA profile
    m = open_measurement(result.path)  # type: ignore[arg-type]
    assert m.meta.status.state is MeasurementState.ABORTED
    assert m.n_sweeps == 2


def test_unexpected_error_marks_failed_and_saves(inst: InstrumentSet, tmp_path: Path) -> None:
    engine = Engine(inst, config(tmp_path))
    original = engine._add_results
    calls = {"n": 0}

    def broken(record: Any, spectrum: Any) -> None:
        calls["n"] += 1
        if calls["n"] == 2:
            raise ZeroDivisionError("bug")
        original(record, spectrum)

    engine._add_results = broken  # type: ignore[method-assign]
    result = engine.run(SingleSweepPlan({"osa": OSA}, repeats=3))
    assert result.state is MeasurementState.FAILED
    assert result.reason == "ZeroDivisionError: bug"
    assert result.sweeps == 1
    assert result.path is not None


# ---------------------------------------------------------------- crash, recovery, resume
def crash_after(inst: InstrumentSet, sweeps: int) -> None:
    osa = sim(inst, "osa")
    original = osa._write
    calls = {"n": 0}

    def crash(head: str, arg: str) -> None:
        if head == "SSI":
            calls["n"] += 1
            if calls["n"] > sweeps:
                raise Crash
        original(head, arg)

    osa._write = crash


def test_crash_leaves_journal_that_can_be_rescued(inst: InstrumentSet, tmp_path: Path) -> None:
    crash_after(inst, 3)
    with pytest.raises(Crash):
        Engine(inst, config(tmp_path)).run(SingleSweepPlan({"osa": OSA}, repeats=10))
    found = find_interrupted(tmp_path)
    assert len(found) == 1
    item = found[0]
    assert item.sweeps_done == 3
    assert item.sweeps_planned == 10
    assert item.mode is MeasurementMode.SINGLE_SWEEP
    assert item.resumable
    assert item.demo
    path = rescue(item.folder)
    assert path is not None
    m = open_measurement(path)
    assert m.meta.status.state is MeasurementState.RECOVERED
    assert "last event: sweep" in (m.meta.status.reason or "")
    assert m.n_sweeps == 3
    assert find_interrupted(tmp_path) == []


def test_resume_after_crash(lab: SimLab, tmp_path: Path) -> None:
    inst = demo_instruments(lab)
    f0 = f_res(lab)
    plan = FrequencyScanPlan(f0 - 20, f0 + 20, 5, {"osa": OSA})
    crash_after(inst, 4)
    with pytest.raises(Crash):
        Engine(inst, config(tmp_path)).run(plan)
    folder = find_interrupted(tmp_path)[0].folder
    # new program start: fresh instruments, OSA back at its defaults
    lab2 = SimLab(seed=3)
    inst2 = demo_instruments(lab2)
    result = Engine(inst2, config(tmp_path)).run(resume=folder)
    assert result.state is MeasurementState.COMPLETE
    assert result.sweeps == 9
    m = open_measurement(result.path)  # type: ignore[arg-type]
    freqs = [s.settings["generator"]["frequency"].value for s in m.meta.sweeps]
    assert freqs == pytest.approx(plan.frequencies_hz)
    # the settings of the first (already done) step were sent again before continuing
    later = m.meta.sweeps[5].settings["osa"]
    assert later["center_wavelength"].value == pytest.approx(1550.1)
    assert later["resolution"].value == pytest.approx(0.03)
    assert m.meta.status.sweeps_done == 9


def test_resume_keeps_manual_value(lab: SimLab, tmp_path: Path) -> None:
    inst = demo_instruments(lab)
    rows = [ParamRow({"manual.supply_voltage": 18})] + [ParamRow({}) for _ in range(3)]
    plan = ParameterScanPlan(["manual.supply_voltage"], rows)
    crash_after(inst, 2)
    with pytest.raises(Crash):
        Engine(inst, config(tmp_path)).run(plan)
    folder = find_interrupted(tmp_path)[0].folder
    asked: list[float | None] = []

    class Answer(AutoInteraction):
        def ask_manual_changed(
            self, key: str, label: str, previous: float | None, unit: str
        ) -> float | None:
            asked.append(previous)
            return None

    result = Engine(demo_instruments(SimLab()), config(tmp_path), interaction=Answer()).run(
        resume=folder
    )
    assert asked == [18.0, 18.0]
    m = open_measurement(result.path)  # type: ignore[arg-type]
    assert [s.settings["manual"]["supply_voltage"].value for s in m.meta.sweeps] == [18] * 4
