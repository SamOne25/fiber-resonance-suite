"""Measurement engine: executes a plan step by step in a worker thread.

Per step: send the instrument settings (empty = keep), wait the settling time after a
frequency change, ask for manual parameters, wait the row delay, run the OSA sweep, read the
scope, store the sweep immediately (crash-safe journal) and report events.

Control from the GUI thread: :meth:`Engine.pause`, :meth:`Engine.resume`, :meth:`Engine.stop`.
Pause and stop act between two sweeps (a running OSA sweep is never cut off) and interrupt
waiting times at once.

Errors of an instrument pause the measurement and ask the user (decision B11): retry, skip,
skip always, or abort and save. Unexpected errors end the measurement as ``failed``; what was
measured is saved automatically. After an abort or error the instruments are put into their
safe state and, if configured, the generator output is switched off (decision C7).
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from frsuite.acquisition.events import (
    AutoInteraction,
    EngineState,
    ErrorDecision,
    Event,
    EventSink,
    Finished,
    Interaction,
    LogMessage,
    Progress,
    StateChanged,
    StepFailure,
    SweepAcquired,
)
from frsuite.acquisition.plan import Plan, Step, plan_from_dict
from frsuite.acquisition.store import JournalStore, MemoryStore, NullStore, Store
from frsuite.analysis.peak import DEFAULT_DETECTION_LIMIT_DBM, peak_raw
from frsuite.core.model import (
    ChannelInfo,
    ChannelRole,
    FloatArray,
    InstrumentInfo,
    MeasurementMeta,
    MeasurementState,
    Quantity,
    Settings,
    Source,
    SweepRecord,
)
from frsuite.instruments.instrument import Instrument, InstrumentError
from frsuite.instruments.procedures import (
    BURST_SETTINGS,
    OSA_SETTINGS,
    apply_settings,
    osa_sweep,
    read_scope,
    read_settings,
    scope_table,
)
from frsuite.instruments.profile import DeviceProfile
from frsuite.instruments.transport import TransportError
from frsuite.io.journal import Journal, JournalSweep

__all__ = [
    "GENERATOR_SETTINGS",
    "Engine",
    "EngineConfig",
    "InstrumentSet",
    "channels_from_roles",
]

log = logging.getLogger(__name__)

GENERATOR_SETTINGS = ("frequency", "pulse_width", "amplitude", "offset", "output")
_ORDER = {
    "osa": OSA_SETTINGS,
    "generator": (*GENERATOR_SETTINGS[:-1], *BURST_SETTINGS, "output"),
}


@dataclass
class InstrumentSet:
    """The instruments of one measurement.

    Attributes:
        osa: OSA (required).
        generator: Function generator (needed for frequency scans and hops).
        scope: Oscilloscope (optional, only read).
        manual: Profile of the manually operated device (labels and units of the manual
            parameters).
        manual_hook: Called with ``(key, value)`` when a manual value is confirmed; the demo
            mode uses it to change the simulated supply voltage.
    """

    osa: Instrument
    generator: Instrument | None = None
    scope: Instrument | None = None
    manual: DeviceProfile | None = None
    manual_hook: Callable[[str, float], None] | None = None

    def get(self, role: str) -> Instrument | None:
        """Instrument of a role or ``None``."""
        return {"osa": self.osa, "generator": self.generator, "scope": self.scope}.get(role)

    def connected(self) -> list[Instrument]:
        """All connected instruments."""
        return [i for i in (self.osa, self.generator, self.scope) if i is not None]

    def infos(self) -> list[InstrumentInfo]:
        """Instrument information for the metadata."""
        infos = [i.info for i in self.connected()]
        if self.manual is not None:
            infos.append(
                InstrumentInfo(
                    role="manual",
                    label=self.manual.label,
                    profile_id=self.manual.id,
                    profile_version=self.manual.version,
                )
            )
        return infos

    def manual_parameter(self, key: str) -> tuple[str, str]:
        """Label and unit of a manual parameter."""
        if self.manual is not None:
            for p in self.manual.manual_parameters:
                if p.get("name") == key:
                    return str(p.get("label", key)), str(p.get("unit", ""))
        return key.replace("_", " "), ""


@dataclass
class EngineConfig:
    """Settings of the engine (from the program settings).

    Attributes:
        base_dir: Folder for the measurements (``None`` = nothing is saved).
        crash_safe: Write every sweep immediately to a journal (decision B10, default on).
            Off: sweeps are kept in memory and written at the end.
        sidecar_json: Also write the ``.json`` next to the ``.npz``.
        settle_after_frequency_s: Waiting time after a frequency change (decision B7).
        generator_off_after_abort: Switch the generator output off after abort/error (C7).
        scope_channels: Scope channels with name and role; recorded channels are read.
        scope_transfer_format: Transfer format of the scope (``None`` = profile default).
        scope_single_acquisition: Read all channels from one acquisition (C5, default off).
        detection_limit_dbm: Lower limit of the OSA (``None`` = from the profile, else
            −120 dBm).
        demo: Demo mode (files get the ``DEMO_`` prefix).
        notes: Notes of the measurement.
        tags: Keywords.
        setup: Setup values (fiber length …).
    """

    base_dir: Path | None = None
    crash_safe: bool = True
    sidecar_json: bool = True
    settle_after_frequency_s: float = 0.2
    generator_off_after_abort: bool = False
    scope_channels: list[ChannelInfo] = field(default_factory=list)
    scope_transfer_format: str | None = None
    scope_single_acquisition: bool = False
    detection_limit_dbm: float | None = None
    demo: bool = False
    notes: str = ""
    tags: list[str] = field(default_factory=list)
    setup: dict[str, Quantity] = field(default_factory=dict)


class _AbortError(Exception):
    """Internal: end the measurement."""

    def __init__(self, state: MeasurementState, reason: str, *, ask_save: bool = False) -> None:
        super().__init__(reason)
        self.state = state
        self.reason = reason
        self.ask_save = ask_save


def _merge(target: Settings, source: Mapping[str, Mapping[str, Any]]) -> Settings:
    for role, values in source.items():
        target.setdefault(role, {}).update(values)
    return target


def _peak(record: SweepRecord) -> tuple[float | None, float | None]:
    """Raw peak level [dBm] and wavelength [nm]."""

    def value(key: str) -> float | None:
        q = record.results.get(key)
        ok = q is not None and q.ok and isinstance(q.value, int | float)
        return float(q.value) if ok and q is not None else None  # type: ignore[arg-type]

    return value("peak_power_raw"), value("peak_wavelength_raw")


def _ordered(role: str, values: Mapping[str, Any]) -> dict[str, Any]:
    order = _ORDER.get(role, ())
    keys = [k for k in order if k in values] + [k for k in values if k not in order]
    return {k: values[k] for k in keys}


class Engine:
    """Runs measurement plans.

    Args:
        instruments: Connected instruments.
        config: Engine settings.
        interaction: Answers questions (GUI dialogs); default: :class:`AutoInteraction`.
        on_event: Receives all events (called from the worker thread).
        clock: Monotonic clock (tests).
    """

    def __init__(
        self,
        instruments: InstrumentSet,
        config: EngineConfig | None = None,
        *,
        interaction: Interaction | None = None,
        on_event: EventSink | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Create the engine."""
        self.instruments = instruments
        self.config = config or EngineConfig()
        self.interaction: Interaction = interaction or AutoInteraction()
        self._on_event = on_event
        self._clock = clock
        self._state = EngineState.IDLE
        self._pause = threading.Event()
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self.result: Finished | None = None
        self.store: Store | None = None
        self._busy = ""
        self._limits_checked = False

    # ------------------------------------------------------------------ control
    @property
    def state(self) -> EngineState:
        """Current state."""
        return self._state

    def start(self, plan: Plan | None = None, *, resume: Path | None = None) -> threading.Thread:
        """Run a plan in a worker thread (see :meth:`run`)."""
        if self._thread is not None and self._thread.is_alive():
            raise RuntimeError("a measurement is already running")
        self._thread = threading.Thread(
            target=self.run,
            args=(plan,),
            kwargs={"resume": resume},
            name="frsuite-engine",
            daemon=True,
        )
        self._thread.start()
        return self._thread

    def wait(self, timeout: float | None = None) -> Finished | None:
        """Wait for the worker thread; returns the result (``None`` while still running)."""
        if self._thread is not None:
            self._thread.join(timeout)
        return self.result

    def pause(self) -> None:
        """Pause after the current sweep (waiting times are interrupted)."""
        if self._state is EngineState.RUNNING:
            self._pause.set()
            self._wake.set()

    def resume(self) -> None:
        """Continue a paused measurement."""
        self._pause.clear()
        self._wake.set()

    def stop(self) -> None:
        """Stop after the current sweep."""
        self._stop.set()
        self._pause.clear()
        self._wake.set()

    # ------------------------------------------------------------------ helpers
    def _emit(self, event: Event) -> None:
        if self._on_event is not None:
            try:
                self._on_event(event)
            except Exception:  # an error in the GUI must not end the measurement
                log.exception("event handler failed")

    def _log(self, level: str, message: str) -> None:
        getattr(log, "warning" if level in ("warning", "attention") else "info")(message)
        self._emit(LogMessage(level, "engine", message))
        if isinstance(self.store, JournalStore):
            self.store.journal.log_event("log", level=level, message=message)

    def _set_state(self, state: EngineState, reason: str | None = None) -> None:
        self._state = state
        self._emit(StateChanged(state, reason))

    def _wait(self, seconds: float) -> None:
        """Interruptible wait; pausing suspends it, stopping ends it."""
        end = self._clock() + max(0.0, seconds)
        while not self._stop.is_set():
            if self._pause.is_set():
                self._checkpoint()
                continue
            remaining = end - self._clock()
            if remaining <= 0:
                return
            self._wake.clear()
            self._wake.wait(min(remaining, 0.25))

    def _checkpoint(self) -> None:
        """Block while paused; raise if stopped."""
        if self._pause.is_set():
            self._set_state(EngineState.PAUSED, "paused by the user")
            if isinstance(self.store, JournalStore):
                self.store.journal.log_event("paused")
            while self._pause.is_set() and not self._stop.is_set():
                self._wake.clear()
                self._wake.wait(0.25)
            if not self._stop.is_set():
                if isinstance(self.store, JournalStore):
                    self.store.journal.log_event("resumed")
                self._set_state(EngineState.RUNNING)
        if self._stop.is_set():
            raise _AbortError(MeasurementState.ABORTED, "stopped by the user", ask_save=True)

    # ------------------------------------------------------------------ run
    def run(self, plan: Plan | None = None, *, resume: Path | None = None) -> Finished:
        """Execute a plan (blocking).

        Args:
            plan: The plan. May be ``None`` when resuming (the plan is read from the journal).
            resume: Journal folder of an interrupted measurement to continue; steps that are
                already stored are skipped.

        Returns:
            The :class:`Finished` event (also in :attr:`result`).
        """
        self._stop.clear()
        self._pause.clear()
        self._limits_checked = False
        self.result = None
        done: set[int] = set()
        previous: SweepRecord | None = None
        sweeps: list[JournalSweep] = []
        if resume is not None:
            journal = Journal.open(resume)
            plan = plan or plan_from_dict(journal.meta.plan)
            self.store = JournalStore(journal)
            done = journal.done_indices()
            sweeps = journal.read_sweeps()
            previous = sweeps[-1].record if sweeps else None
            journal.log_event("resumed_after_interruption", done=len(done))
        if plan is None:
            raise ValueError("a plan is needed")
        plan.check()
        plan.reset()
        if resume is None:
            self.store = self._create_store(plan)
        elif plan.dynamic:
            for sweep in sweeps:
                plan.observe(sweep.record.index, *_peak(sweep.record))
        assert self.store is not None
        self._set_state(EngineState.RUNNING)
        skipped: list[int] = []
        state, reason = MeasurementState.COMPLETE, None
        try:
            state, reason = self._loop(plan, done, previous, skipped)
        except _AbortError as stop:
            state, reason = stop.state, stop.reason
            if stop.ask_save and plan.planned_steps is None:
                state = MeasurementState.COMPLETE  # endless plans end by stopping
            elif (
                stop.ask_save
                and self.store.sweeps
                and not self.interaction.save_on_stop(self.store.sweeps)
            ):
                self.store.discard()
                self.safe_state(state)
                return self._finish(state, None, reason, skipped)
        except Exception as exc:  # unexpected: save what we have
            log.exception("measurement failed")
            state, reason = MeasurementState.FAILED, f"{type(exc).__name__}: {exc}"
        if state is not MeasurementState.COMPLETE:
            self.safe_state(state)
        self._ask_notes()
        try:
            path = self.store.finalize(state, reason)
        except Exception as exc:
            log.exception("saving failed")
            self._log("error", f"saving failed: {exc}")
            path = None
            state, reason = MeasurementState.FAILED, f"saving failed: {exc}"
        return self._finish(state, path, reason, skipped)

    def _ask_notes(self) -> None:
        """Optional note dialog before saving (decision D6).

        Calls ``interaction.edit_notes(notes, tags, sweeps)`` if the interaction offers it; it
        returns ``(notes, tags)`` or ``None`` (unchanged). The measured data are not touched.
        """
        ask = getattr(self.interaction, "edit_notes", None)
        store = self.store
        if ask is None or store is None or not store.saves or store.sweeps == 0:
            return
        if isinstance(store, JournalStore):
            meta = store.journal.meta
        elif isinstance(store, MemoryStore):
            meta = store.meta
        else:
            return
        try:
            answer = ask(meta.notes, list(meta.tags), store.sweeps)
        except Exception:  # a failing dialog must never lose the measurement
            log.exception("note dialog failed")
            return
        if answer is None:
            return
        meta.notes, meta.tags = str(answer[0]), [str(t) for t in answer[1]]
        if isinstance(store, JournalStore):
            store.journal.write_header()

    def _finish(
        self, state: MeasurementState, path: Path | None, reason: str | None, skipped: list[int]
    ) -> Finished:
        sweeps = self.store.sweeps if self.store is not None else 0
        self.result = Finished(state, path, reason, sweeps, skipped)
        self._set_state(EngineState.FINISHED, reason)
        self._emit(self.result)
        return self.result

    def _create_store(self, plan: Plan) -> Store:
        cfg = self.config
        if not plan.saves or cfg.base_dir is None:
            return NullStore()
        meta = MeasurementMeta(
            mode=plan.mode,
            started=datetime.now(),
            plan=plan.to_dict(),
            instruments=self.instruments.infos(),
            channels=list(cfg.scope_channels),
            setup=dict(cfg.setup),
            notes=cfg.notes,
            tags=list(cfg.tags),
            demo=cfg.demo,
        )
        meta.status.sweeps_planned = plan.planned_steps
        if cfg.crash_safe:
            return JournalStore(Journal.create(cfg.base_dir, meta))
        return MemoryStore(meta, cfg.base_dir, sidecar_json=cfg.sidecar_json)

    def _detection_limit(self) -> float | None:
        if self.config.detection_limit_dbm is not None:
            return self.config.detection_limit_dbm
        value = self.instruments.osa.profile.properties.get("detection_limit_dbm")
        return float(value) if isinstance(value, int | float) else DEFAULT_DETECTION_LIMIT_DBM

    def _loop(
        self,
        plan: Plan,
        done: set[int],
        previous: SweepRecord | None,
        skipped: list[int],
    ) -> tuple[MeasurementState, str | None]:
        assert self.store is not None
        current: Settings = self._read_initial_settings()
        manual: dict[str, float | None] = {}
        if previous is not None:
            for key, q in previous.settings.get("manual", {}).items():
                manual[key] = q.value if isinstance(q.value, int | float) else None
        carry: Settings = {}
        skip_always = False
        planned = plan.planned_steps
        summary: str | None = None
        self._check_scope_running()
        started = self._clock()
        executed = 0
        for step in plan.steps():
            if plan.dynamic and plan.summary() not in (None, summary):
                summary = self._plan_changed(plan)
                planned = plan.planned_steps
            if step.index in done:
                _merge(carry, step.settings)  # resumed: re-send the settings of skipped steps
                continue
            self._checkpoint()
            settings = _merge(carry, step.settings)
            carry = {}
            attempt = 0
            while True:
                attempt += 1
                try:
                    record = self._run_step(step, settings, current, manual)
                    plan.observe(step.index, *_peak(record))
                    break
                except (InstrumentError, TransportError) as exc:
                    failure = self._failure(step, exc, attempt)
                    self._log("warning", f"step {step.index}: {failure.message}")
                    decision = (
                        ErrorDecision.SKIP if skip_always else self.interaction.on_error(failure)
                    )
                    if decision is ErrorDecision.RETRY:
                        self._checkpoint()
                        continue
                    if decision in (ErrorDecision.SKIP, ErrorDecision.SKIP_ALWAYS):
                        skip_always |= decision is ErrorDecision.SKIP_ALWAYS
                        skipped.append(step.index)
                        carry = settings
                        if isinstance(self.store, JournalStore):
                            self.store.journal.log_event(
                                "skipped", index=step.index, reason=failure.message
                            )
                        break
                    raise _AbortError(
                        MeasurementState.ABORTED, f"aborted after error: {failure.message}"
                    ) from exc
            executed += 1
            done_count = len(done) + executed
            elapsed = self._clock() - started
            remaining = None
            if planned is not None:
                remaining = elapsed / executed * max(0, planned - done_count)
            self._emit(Progress(done_count, planned, step.label, elapsed, remaining))
            ask = step.last_in_round and getattr(plan, "ask_after_round", False)
            if ask and not self.interaction.continue_after_round(step.round):
                return MeasurementState.COMPLETE, f"stopped after round {step.round + 1}"
        if plan.dynamic and plan.summary() not in (None, summary):
            self._plan_changed(plan)
        return MeasurementState.COMPLETE, None

    def _plan_changed(self, plan: Plan) -> str | None:
        """Report what a dynamic plan decided and store it with the measurement."""
        summary = plan.summary()
        if summary is None:
            return None
        self._log("notice", summary)
        store = self.store
        if isinstance(store, JournalStore):
            meta = store.journal.meta
        elif isinstance(store, MemoryStore):
            meta = store.meta
        else:
            return summary
        meta.plan = plan.to_dict()
        meta.status.sweeps_planned = plan.planned_steps
        if isinstance(store, JournalStore):
            store.journal.write_header()
        return summary

    def _check_scope_running(self) -> None:
        """Warn if the scope is stopped: every sweep would store the same old trace."""
        scope = self.instruments.scope
        if (
            scope is None
            or not scope.has("get_acquisition_state")
            or not any(c.recorded for c in self.config.scope_channels)
        ):
            return
        q = scope.read_quantity("get_acquisition_state")
        if q.ok and not q.value:
            self._log(
                "attention",
                "The oscilloscope is stopped: every sweep stores the same old trace. Press Run "
                "on the scope or in the instrument control.",
            )

    def _failure(self, step: Step, exc: Exception, attempt: int) -> StepFailure:
        if isinstance(exc, InstrumentError):
            return StepFailure(
                step.index,
                step.label,
                self._busy,
                exc.action,
                exc.command,
                str(exc),
                exc.kind,
                attempt,
            )
        return StepFailure(
            step.index, step.label, self._busy, None, None, str(exc), "transport", attempt
        )

    def _read_initial_settings(self) -> Settings:
        current: Settings = {"osa": read_settings(self.instruments.osa, OSA_SETTINGS)}
        if self.instruments.generator is not None:
            gen = self.instruments.generator
            current["generator"] = read_settings(gen, GENERATOR_SETTINGS)
            if gen.has("get_burst"):
                state = gen.read_quantity("get_burst")
                current["generator"]["burst"] = state
                if state.ok and state.value:
                    current["generator"] |= read_settings(gen, ("burst_cycles", "burst_period"))
        return current

    def _run_step(
        self,
        step: Step,
        settings: Settings,
        current: Settings,
        manual: dict[str, float | None],
    ) -> SweepRecord:
        assert self.store is not None
        cfg = self.config
        started = datetime.now()
        freq_changed = False
        for role, values in settings.items():
            values = {k: v for k, v in values.items() if v is not None}
            if not values:
                continue
            inst = self.instruments.get(role)
            self._busy = inst.profile.label if inst is not None else role
            if inst is None:
                raise InstrumentError("not_supported", f"{role}.settings", f"no {role} connected")
            result = apply_settings(inst, _ordered(role, values))
            current.setdefault(role, {}).update(result)
            freq_changed |= role == "generator" and "frequency" in values
        gen = self.instruments.generator
        if gen is not None and gen.guard is not None and not self._limits_checked:
            self._busy = gen.profile.label
            gen.guard.check_running(gen)  # values the plan does not set
            self._limits_checked = True
        if freq_changed and cfg.settle_after_frequency_s > 0:
            self._wait(cfg.settle_after_frequency_s)
        self._ask_manual(step, manual)
        if step.delay_s > 0:
            self._wait(step.delay_s)
        if self._stop.is_set():
            raise _AbortError(MeasurementState.ABORTED, "stopped by the user", ask_save=True)
        self._busy = self.instruments.osa.profile.label
        spectrum = osa_sweep(self.instruments.osa)
        scope_arr, scope_settings = self._read_scope()
        record = SweepRecord(step.index, started, datetime.now(), label=step.label, note=step.note)
        for role, values in current.items():
            record.settings[role] = dict(values)
        if scope_settings:
            record.settings["scope"] = scope_settings
        if manual:
            units = {k: self.instruments.manual_parameter(k)[1] for k in manual}
            record.settings["manual"] = {
                k: Quantity.manual(v, units[k]) if v is not None else Quantity.missing(units[k])
                for k, v in manual.items()
            }
        record.settings["timing"] = {
            "settle_after_frequency": Quantity(cfg.settle_after_frequency_s, "s", Source.CONFIG),
            "row_delay": Quantity(step.delay_s, "s", Source.CONFIG),
        }
        self._add_results(record, spectrum)
        self.store.append(record, spectrum, scope_arr)
        self._emit(SweepAcquired(record, spectrum, scope_arr, self.store.saves))
        return record

    def _ask_manual(self, step: Step, manual: dict[str, float | None]) -> None:
        hook = self.instruments.manual_hook
        gen = self.instruments.generator
        for key, value in step.manual.items():
            label, unit = self.instruments.manual_parameter(key)
            supply = gen is not None and gen.guard is not None and key == "supply_voltage"
            if value is not None:
                if supply:
                    assert gen is not None
                    assert gen.guard is not None
                    self._busy = gen.profile.label
                    gen.guard.check_supply(gen, float(value))
                if not self.interaction.set_manual(key, label, float(value), unit):
                    raise _AbortError(
                        MeasurementState.ABORTED, "stopped by the user", ask_save=True
                    )
                manual[key] = float(value)
            else:
                new = self.interaction.ask_manual_changed(key, label, manual.get(key), unit)
                if new is not None:
                    manual[key] = float(new)
                else:
                    manual.setdefault(key, None)
            current = manual.get(key)
            if hook is not None and current is not None:
                hook(key, current)
            if supply and current is not None:
                assert gen is not None
                assert gen.guard is not None
                gen.guard.supply_voltage_v = current
                if value is None:  # already set by hand
                    gen.guard.check_supply(gen, current)

    def _read_scope(self) -> tuple[FloatArray | None, dict[str, Quantity]]:
        scope = self.instruments.scope
        channels = [c.channel for c in self.config.scope_channels if c.recorded]
        if scope is None or not channels:
            return None, {}
        self._busy = scope.profile.label
        traces, settings = read_scope(
            scope,
            channels,
            transfer_format=self.config.scope_transfer_format,
            single_acquisition=self.config.scope_single_acquisition,
        )
        for ch, tr in traces.items():
            settings[f"channel_scale_{ch}"] = tr.settings["channel_scale"]
            x_incr = tr.settings["x_increment"]
            settings.setdefault("sample_interval", x_incr)
            settings.setdefault("x_zero", tr.settings["x_zero"])
        return scope_table(traces), settings

    def _add_results(self, record: SweepRecord, spectrum: FloatArray) -> None:
        try:
            pk = peak_raw(spectrum[:, 0], spectrum[:, 1], self._detection_limit())
        except ValueError as exc:
            record.results["peak_power_raw"] = Quantity.missing("dBm", str(exc))
            record.results["peak_wavelength_raw"] = Quantity.missing("nm", str(exc))
            return
        record.results["peak_power_raw"] = Quantity(pk.power_dbm, "dBm", Source.DERIVED)
        record.results["peak_wavelength_raw"] = Quantity(pk.wavelength_nm, "nm", Source.DERIVED)

    def safe_state(self, state: MeasurementState) -> None:
        """Bring the instruments into a safe state after abort or error."""
        for inst in self.instruments.connected():
            try:
                inst.safe_state()
            except (InstrumentError, TransportError) as exc:
                self._log("warning", f"{inst.profile.label}: safe state failed: {exc}")
        gen = self.instruments.generator
        if self.config.generator_off_after_abort and gen is not None and gen.has("set_output"):
            try:
                gen.set("set_output", False)
                self._log("info", f"generator output switched off ({state.value})")
            except (InstrumentError, TransportError) as exc:
                self._log("warning", f"generator output could not be switched off: {exc}")


def channels_from_roles(
    roles: Mapping[str, str], names: Mapping[str, str] | None = None
) -> list[ChannelInfo]:
    """Helper: scope channel list from ``{"CH2": "electrical_pulse", …}``."""
    names = names or {}
    out = []
    for ch in ("CH1", "CH2", "CH3", "CH4"):
        role = ChannelRole(roles.get(ch, ChannelRole.UNUSED.value))
        out.append(ChannelInfo(ch, names.get(ch, ""), role, role is not ChannelRole.UNUSED))
    return out
