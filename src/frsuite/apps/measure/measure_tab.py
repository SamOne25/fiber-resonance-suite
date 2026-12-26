"""Measurement user interface (stage 6).

The tab holds the control bar, the live spectrum and the key figure tiles. Its side panels
(instrument settings with the frequency control, the areas of the measurement modes and the
scope view) are created here and added by the main window as detachable dock panels.

Only the engine talks to the instruments while a measurement runs; the GUI receives its events
through :class:`~frsuite.gui_common.engine_bridge.EventBridge` and answers its questions with
dialogs (:class:`~frsuite.apps.measure.dialogs.MeasureAsker`).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import QScrollArea, QSplitter, QTabWidget, QVBoxLayout, QWidget

from frsuite.acquisition.engine import Engine, EngineConfig, InstrumentSet
from frsuite.acquisition.events import (
    EngineState,
    Event,
    Finished,
    LogMessage,
    Progress,
    StateChanged,
    SweepAcquired,
)
from frsuite.acquisition.plan import (
    AdaptiveScanPlan,
    HopPlan,
    LivePlan,
    Plan,
    PlanError,
    SingleSweepPlan,
)
from frsuite.acquisition.precheck import check_plans
from frsuite.acquisition.recovery import load_plan
from frsuite.acquisition.sequence import (
    BlockStarted,
    MeasureBlock,
    Sequence,
    SequenceFinished,
    SequenceRunner,
    SequenceWaiting,
)
from frsuite.apps.measure.control_bar import MODES, ControlBar
from frsuite.apps.measure.dialogs import MeasureAsker
from frsuite.apps.measure.freqscan_area import FrequencyScanArea
from frsuite.apps.measure.frequency_control import FrequencyControl
from frsuite.apps.measure.hop_area import HopArea
from frsuite.apps.measure.instrument_control import InstrumentControl
from frsuite.apps.measure.live_eval import LiveValues, evaluate_sweep, quantity_value
from frsuite.apps.measure.paramscan_area import ParameterScanArea
from frsuite.apps.measure.scope_view import ScopeView
from frsuite.apps.measure.sequence_area import SequenceArea
from frsuite.apps.measure.settings_panel import SettingsPanel
from frsuite.apps.measure.spectrum_view import SpectrumView
from frsuite.apps.measure.tiles import TilePanel
from frsuite.core.favorites import FavoriteStore
from frsuite.core.model import MeasurementState
from frsuite.core.settings import Settings
from frsuite.gui_common.engine_bridge import EventBridge, GuiInteraction
from frsuite.gui_common.instrument_manager import InstrumentManager
from frsuite.gui_common.worker import pending_tasks, run_async

__all__ = ["MeasurementTab"]

log = logging.getLogger(__name__)

AREA_TABS = {"frequency_scan": 0, "parameter_scan": 1, "multi_frequency_hop": 2, "sequence": 3}
NEEDS_GENERATOR = ("frequency_scan", "multi_frequency_hop")


class MeasurementTab(QWidget):
    """Measurement user interface.

    Args:
        settings: Program settings.
        manager: Instruments of the setup.
        favorites: Favourite frequencies.
        state_file: ``measure.json`` with the last inputs (``None`` = not saved).
        open_console: ``(instrument label, command)`` → show the SCPI console prefilled.

    Signals:
        message: ``(level, text)`` for the notification bar.
        command_failed: ``(text, instrument label, command)``: a command outside a measurement
            failed or was not accepted.
        finished: The :class:`Finished` event of a measurement.
        area_requested: Plan kind whose area should be shown (mode changed).
        sweep_shown: Every sweep with its live values (for the overview tab).
    """

    message = Signal(str, str)
    command_failed = Signal(str, str, str)
    finished = Signal(object)
    area_requested = Signal(str)
    sweep_shown = Signal(object, object)
    """``(SweepAcquired, LiveValues)`` of every shown sweep (overview tab)."""

    def __init__(
        self,
        settings: Settings,
        manager: InstrumentManager,
        favorites: FavoriteStore,
        state_file: Path | None = None,
        open_console: Callable[[str, str], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        """Create the tab and its panels."""
        super().__init__(parent)
        self.settings = settings
        self.manager = manager
        self.favorites = favorites
        self.state_file = state_file

        # central part
        self.control = ControlBar()
        self.spectrum = SpectrumView()
        self.tiles = TilePanel()
        split = QSplitter(Qt.Orientation.Vertical)
        split.addWidget(self.spectrum)
        split.addWidget(self.tiles)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.addWidget(self.control)
        lay.addWidget(split, 1)

        # side panels (docked by the main window)
        self.frequency = FrequencyControl(favorites)
        self.instrument_settings = SettingsPanel(manager)
        side = QWidget()
        sl = QVBoxLayout(side)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.addWidget(self.frequency)
        sl.addWidget(self.instrument_settings, 1)
        self.settings_widget = QScrollArea()
        self.settings_widget.setWidgetResizable(True)
        self.settings_widget.setWidget(side)
        self.freqscan = FrequencyScanArea(favorites, settings, self._fiber_length)
        self.instrument_settings.fiber.textChanged.connect(self.freqscan.update_preview)
        self.instrument_settings.supply.textChanged.connect(self._supply_changed)
        self.paramscan = ParameterScanArea(manager)
        self.hop = HopArea(favorites)
        self.modes = QTabWidget()
        self.modes.addTab(self.freqscan, "Frequency scan")
        self.modes.addTab(self.paramscan, "Parameter scan")
        self.modes.addTab(self.hop, "Frequency hop")
        self.sequence = SequenceArea(
            self._sequence_block, self._load_block, self.instrument_settings.settings
        )
        self.modes.addTab(self.sequence, "Sequence")
        self.scope = ScopeView(manager)
        self.instrument_control = InstrumentControl(manager, self.scope)

        # engine plumbing
        self.bridge = EventBridge(self)
        self.asker = MeasureAsker(self, settings, open_console)
        self.interaction = GuiInteraction(self.asker, self, self.bridge)
        self.engine: Engine | SequenceRunner | None = None
        self.plan: Plan | None = None
        self._start_worker: Callable[[], object] | None = None
        self.state = EngineState.IDLE
        self.sweep_s = 1.5
        self.last_finished: Finished | None = None
        self._last_sweep: SweepAcquired | None = None
        self._start_tries = 0

        self.bridge.received.connect(self._on_event)
        self.control.start_clicked.connect(self.start)
        self.control.pause_clicked.connect(self.pause_resume)
        self.control.stop_clicked.connect(self.stop)
        self.control.mode_changed.connect(self._mode_changed)
        self.frequency.frequency_requested.connect(self.set_frequency)
        self.frequency.favorites_changed.connect(self._favorites_changed)
        self.freqscan.frequency_requested.connect(self._go_to_frequency)
        self.spectrum.resolution_changed.connect(self._evaluate_again)
        for w in (
            self.instrument_settings,
            self.scope,
            self.freqscan,
            self.sequence,
            self.instrument_control,
        ):
            w.message.connect(self.message)
        for w in (self.instrument_settings, self.instrument_control):
            w.command_failed.connect(self.command_failed)
        self.instrument_control.generator_read.connect(self._generator_read)
        manager.changed.connect(lambda _r: self._instruments_changed())
        self.restore_state()
        self.set_performance(bool(settings.get("general.performance_mode")))
        self._instruments_changed()

    # ------------------------------------------------------------------ helpers
    @property
    def busy(self) -> bool:
        """A measurement runs (or is being stopped)."""
        return self.engine is not None and self.state in (
            EngineState.RUNNING,
            EngineState.PAUSED,
            EngineState.STOPPING,
        )

    def _notify(self, level: str, text: str) -> None:
        try:
            self.message.emit(level, text)
        except RuntimeError:  # the window is already closed
            log.warning(text)

    def _mode_changed(self, kind: str) -> None:
        if kind in AREA_TABS:
            self.modes.setCurrentIndex(AREA_TABS[kind])
        self.area_requested.emit(kind)

    def _fiber_length(self) -> float | None:
        q = self.instrument_settings.setup().get("fiber_length")
        try:
            value = q.to("m") if q is not None and q.ok else None
        except ValueError:  # the unit was typed in and is unknown
            value = None
        return float(value) if isinstance(value, int | float) else None

    def _supply_changed(self) -> None:
        self.manager.set_supply_voltage(self.instrument_settings.supply_voltage())

    def _go_to_frequency(self, hz: float) -> None:
        self.frequency.spin.setValue(hz)
        self.set_frequency(hz)

    def _favorites_changed(self) -> None:
        self.freqscan.refresh_favorites()
        self.hop.refresh_favorites()

    def _instruments_changed(self) -> None:
        conn = self.manager.connected()
        self.control.demo.setVisible(any(i.simulated for i in conn.values()))
        self.scope.base_dir = self._data_dir()

    def set_performance(self, on: bool) -> None:
        """Performance mode: lighter drawing, no live evaluation (measuring is unchanged)."""
        self.spectrum.set_performance(on)

    def _data_dir(self) -> Path:
        return Path(str(self.settings.get("general.data_dir")))

    def _set_locked(self, locked: bool) -> None:
        self.instrument_settings.setEnabled(not locked)
        live = isinstance(self.plan, LivePlan)
        self.frequency.setEnabled(not locked or live)
        for area in (self.freqscan, self.paramscan, self.hop, self.sequence):
            area.set_locked(locked)
        self.instrument_control.set_locked(locked)
        self.scope.set_locked(locked)

    # ------------------------------------------------------------------ building
    def instrument_set(self) -> InstrumentSet | None:
        """Instruments for a measurement (``None`` and a message if the OSA is missing)."""
        conn = self.manager.connected()
        osa = conn.get("osa")
        if osa is None:
            self._notify("error", "The OSA is not connected. Connect it under Tools → Instruments.")
            return None
        manual = self.manager.profiles.get(self.manager.roles["manual"].profile)
        self._supply_changed()
        hook = None
        if osa.simulated:
            lab = self.manager.lab

            def hook(key: str, value: float) -> None:
                if key == "supply_voltage":
                    lab.supply_voltage_v = value

            supply = self.instrument_settings.supply_voltage()
            if supply is not None:
                lab.supply_voltage_v = supply
        return InstrumentSet(osa, conn.get("generator"), conn.get("scope"), manual, hook)

    def engine_config(self, instruments: InstrumentSet) -> EngineConfig:
        """Engine settings from the program settings and the panels."""
        s = self.settings
        return EngineConfig(
            base_dir=self._data_dir(),
            crash_safe=bool(s.get("saving.crash_safe")),
            settle_after_frequency_s=float(s.get("timing.settling_time_s")),
            generator_off_after_abort=bool(s.get("instruments.generator_off_after_abort")),
            scope_channels=self.scope.channels() if instruments.scope is not None else [],
            detection_limit_dbm=float(s.get("analysis.detection_limit_dbm")),
            demo=any(i.simulated for i in instruments.connected()),
            setup=self.instrument_settings.setup(),
        )

    def build_plan(self, kind: str) -> Plan:
        """The plan of a mode from the inputs.

        Raises:
            PlanError: Invalid inputs.
        """
        try:
            base = self.instrument_settings.settings()
        except ValueError as exc:
            raise PlanError([str(exc)]) from exc
        if kind == "live":
            p: Plan = LivePlan(base, float(self.settings.get("measure.live_interval_s")))
        elif kind == "single_sweep":
            p = SingleSweepPlan(base, self.control.repeats.value())
        elif kind == "frequency_scan":
            p = self.freqscan.plan(base)
        elif kind == "parameter_scan":
            p = self.paramscan.plan(base)
        elif kind == "multi_frequency_hop":
            p = self.hop.plan(base)
        else:
            raise PlanError([f"unknown mode {kind}"])
        p.check()
        return p

    def _sequence_block(self, kind: str) -> MeasureBlock:
        """Measurement block for the sequence from the current inputs."""
        plan = self.build_plan(kind)
        inputs: dict[str, Any] = {"settings": self.instrument_settings.state()}
        areas: dict[str, Any] = {
            "frequency_scan": self.freqscan,
            "parameter_scan": self.paramscan,
            "multi_frequency_hop": self.hop,
        }
        if kind in areas:
            inputs["area"] = areas[kind].state()
        else:
            inputs["repeats"] = self.control.repeats.value()
        return MeasureBlock(plan, inputs=inputs)

    def _load_block(self, block: MeasureBlock) -> None:
        """Show the inputs of a sequence block in the panels."""
        inputs = block.inputs
        areas: dict[str, Any] = {
            "frequency_scan": self.freqscan,
            "parameter_scan": self.paramscan,
            "multi_frequency_hop": self.hop,
        }
        try:
            if isinstance(inputs.get("settings"), dict):
                self.instrument_settings.restore(inputs["settings"])
            if block.plan.kind in areas and isinstance(inputs.get("area"), dict):
                areas[block.plan.kind].restore(inputs["area"])
            elif isinstance(inputs.get("repeats"), int):
                self.control.repeats.setValue(inputs["repeats"])
        except (ValueError, TypeError, KeyError) as exc:
            self._notify("warning", f"Not all inputs of the block can be loaded: {exc}")

    # ------------------------------------------------------------------ control
    def start(self) -> bool:
        """Start the selected mode; returns True if the measurement started."""
        if self.busy:
            return False
        kind = self.control.current_mode()
        if kind == "sequence":
            return self._launch_sequence()
        try:
            plan = self.build_plan(kind)
        except PlanError as exc:
            self._notify("error", f"{MODES[kind]}: " + "; ".join(exc.problems))
            return False
        return self._launch(plan, None)

    def resume_interrupted(self, folder: Path) -> bool:
        """Continue an interrupted measurement from its journal folder."""
        if self.busy:
            self._notify("warning", "A measurement is running; resume it afterwards.")
            return False
        try:
            plan = load_plan(folder)
        except (OSError, ValueError) as exc:
            self._notify("error", f"The measurement cannot be resumed: {exc}")
            return False
        if plan.kind in MODES:
            self.control.set_mode(plan.kind)
        return self._launch(plan, folder)

    def _launch(self, plan: Plan, resume: Path | None) -> bool:
        prepared = self._prepare([plan])
        if prepared is None:
            return False
        engine = Engine(*prepared, interaction=self.interaction, on_event=self.bridge)
        self._begin(engine, lambda: engine.start(plan, resume=resume), plan)
        return True

    def _launch_sequence(self) -> bool:
        try:
            seq: Sequence = self.sequence.sequence()
        except PlanError as exc:
            self._notify("error", f"{MODES['sequence']}: " + "; ".join(exc.problems))
            return False
        prepared = self._prepare([b.plan for b in seq.blocks if isinstance(b, MeasureBlock)])
        if prepared is None:
            return False
        first = self.sequence.first_block()
        runner = SequenceRunner(*prepared, interaction=self.interaction, on_event=self.bridge)
        self.sequence.reset()
        self._begin(runner, lambda: runner.start(seq, first), None)
        return True

    def _prepare(self, plans: list[Plan]) -> tuple[InstrumentSet, EngineConfig] | None:
        """Check instruments and data folder; ``None`` and a message if something is missing."""
        if self.instrument_control.sweeping:
            self._notify(
                "warning",
                "The OSA is still busy with a command of the instrument control. Start again "
                "when it has finished.",
            )
            return None
        instruments = self.instrument_set()
        if instruments is None:
            return None
        for plan in plans:
            if plan.kind in NEEDS_GENERATOR and instruments.generator is None:
                self._notify(
                    "error", f"{MODES[plan.kind]} needs the function generator (not connected)."
                )
                return None
        problems, warnings = check_plans(
            plans, self.manager.guard.limits, self.manager.guard.supply_voltage_v
        )
        if problems:
            self._notify("error", "The measurement was not started: " + "; ".join(problems))
            return None
        for text in warnings:
            self._notify("warning", text)
        config = self.engine_config(instruments)
        if any(p.saves for p in plans) and config.base_dir is not None:
            try:
                config.base_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                self._notify("error", f"The data folder cannot be created: {exc}")
                return None
        return instruments, config

    def _begin(
        self, engine: Engine | SequenceRunner, start: Callable[[], object], plan: Plan | None
    ) -> None:
        self.interaction.closing = False
        self.engine = engine
        self._start_worker = start
        self.plan = plan
        self.state = EngineState.RUNNING
        self.control.set_state(EngineState.RUNNING)
        self.control.set_progress(None)
        self._set_locked(True)
        self.spectrum.show_sweep(None)
        for area in (self.freqscan, self.hop):
            area.reset()
        self._start_tries = 0
        self._start_engine()

    def _start_engine(self) -> None:
        # instrument commands started from the GUI (read settings, scope) finish first
        if pending_tasks() and self._start_tries < 100:
            self._start_tries += 1
            QTimer.singleShot(50, self._start_engine)
            return
        if self.engine is None or self._start_worker is None:
            return
        start, self._start_worker = self._start_worker, None
        start()
        log.info("Measurement started: %s", self.plan.kind if self.plan else "sequence")

    def pause_resume(self) -> None:
        """Pause, or resume a paused measurement."""
        if self.engine is None:
            return
        if self.state is EngineState.PAUSED:
            self.engine.resume()
        else:
            self.engine.pause()

    def stop(self) -> None:
        """Stop after the current sweep (asks whether to save)."""
        if self.engine is not None and self.busy:
            self.state = EngineState.STOPPING
            self.control.set_state(EngineState.STOPPING)
            self.engine.stop()

    def stop_and_wait(self, timeout_s: float = 30.0) -> None:
        """Stop for closing the window: what was measured is saved without questions."""
        if self.engine is None or not self.busy:
            return
        self.interaction.closing = True
        self.bridge.closing = True
        self.interaction.cancel_pending()
        self.engine.stop()
        self.engine.wait(timeout_s)

    # ------------------------------------------------------------------ frequency
    def set_frequency(self, hz: float) -> None:
        """Send a frequency: to the live plan while live mode runs, else directly."""
        if isinstance(self.plan, LivePlan) and self.busy:
            self.plan.update("generator", "frequency", hz)
            return
        if self.busy:
            return
        gen = self.manager.connected().get("generator")
        if gen is None:
            self._notify("warning", "The function generator is not connected.")
            return

        def work() -> Any:
            return gen.set("set_frequency", hz)

        def done(q: Any) -> None:
            self.frequency.show_readback(q.to("Hz") if q.ok else None)

        def failed(exc: BaseException, _tb: str) -> None:
            self.command_failed.emit(
                f"Setting the frequency failed: {exc}",
                gen.profile.label,
                getattr(exc, "command", None) or "",
            )

        run_async(work, done, failed, serial=True)

    def _generator_read(self, values: Any) -> None:
        q = values.get("frequency")
        if q is not None and q.ok:
            self.frequency.show_readback(q.to("Hz"))

    # ------------------------------------------------------------------ events
    def _on_event(self, ev: Event) -> None:
        if isinstance(ev, StateChanged):
            if ev.state is not EngineState.FINISHED:
                self.state = ev.state
                self.control.set_state(ev.state)
        elif isinstance(ev, Progress):
            self.control.set_progress(ev)
        elif isinstance(ev, SweepAcquired):
            self._on_sweep(ev)
        elif isinstance(ev, LogMessage):
            bad = ev.level in ("warning", "error", "attention")
            logging.getLogger("frsuite.engine").log(
                logging.WARNING if bad else logging.INFO, ev.message
            )
            if ev.level in ("notice", "attention"):
                self._notify("warning" if bad else "info", ev.message)
        elif isinstance(ev, BlockStarted):
            self.plan = ev.plan
            self.control.set_progress(None)
            for area in (self.freqscan, self.hop):
                area.reset()
            self.sequence.on_block(ev)
        elif isinstance(ev, SequenceWaiting):
            self.sequence.on_waiting(ev)
        elif isinstance(ev, Finished):
            self._on_finished(ev)

    def _on_sweep(self, ev: SweepAcquired) -> None:
        rec = ev.record
        if rec.started is not None and rec.finished is not None:
            d = (rec.finished - rec.started).total_seconds()
            if d > 0:
                self.sweep_s = 0.7 * self.sweep_s + 0.3 * d
        self._last_sweep = ev
        values = self._evaluate(ev)
        self.spectrum.show_sweep(ev.spectrum, values)
        self.tiles.add(values)
        f = quantity_value(rec, "generator", "frequency", "Hz")
        if f is not None:
            self.frequency.show_readback(f)
        kind = self.plan.kind if self.plan is not None else self.control.current_mode()
        if kind == "frequency_scan":
            self.freqscan.on_sweep(ev)
        elif kind == "multi_frequency_hop":
            freqs = self.plan.frequencies_hz if isinstance(self.plan, HopPlan) else []
            self.hop.on_sweep(ev, freqs)
        if ev.scope is not None:
            self.scope.show_table(ev.scope)
        self.sweep_shown.emit(ev, values)

    def _evaluate(self, ev: SweepAcquired) -> LiveValues:
        full = bool(self.settings.get("measure.live_evaluation")) and not bool(
            self.settings.get("general.performance_mode")
        )
        rbw, points = self.spectrum.manual_resolution()
        return evaluate_sweep(
            ev.spectrum,
            ev.record,
            detection_limit_dbm=float(self.settings.get("analysis.detection_limit_dbm")),
            full=full,
            rbw_nm=rbw,
            points=points,
        )

    def _evaluate_again(self) -> None:
        """Other RBW or points: show the latest sweep with them (the next ones follow)."""
        if self._last_sweep is not None and self.spectrum.spectrum is not None:
            values = self._evaluate(self._last_sweep)
            self.spectrum.show_sweep(self._last_sweep.spectrum, values)
            self.tiles.update_values(values)

    def _on_finished(self, ev: Finished) -> None:
        self.last_finished = ev
        self.state = EngineState.FINISHED
        self.control.set_state(EngineState.FINISHED)
        if isinstance(self.plan, AdaptiveScanPlan):
            self.freqscan.show_found(self.plan.found or [])
        self.plan = None
        self._set_locked(False)
        for area in (self.freqscan, self.paramscan, self.hop, self.sequence):
            area.sweep_s = self.sweep_s
            area.update_preview()
        if isinstance(ev, SequenceFinished):
            self.sequence.on_finished(ev)
            ok = ev.state is MeasurementState.COMPLETE and not ev.failed_blocks
            self._notify("success" if ok else "warning", self.sequence.progress.text())
        elif ev.path is not None:
            level = {
                MeasurementState.COMPLETE: "success",
                MeasurementState.ABORTED: "warning",
            }.get(ev.state, "error")
            text = f"Measurement saved ({ev.state.value}, {ev.sweeps} sweeps): {ev.path}"
            if ev.skipped:
                text += f" - {len(ev.skipped)} step(s) skipped"
            self._notify(level, text)
        elif ev.state is MeasurementState.FAILED:
            self._notify("error", f"Measurement failed: {ev.reason}")
        elif ev.state is MeasurementState.ABORTED and ev.sweeps:
            self._notify("info", "Measurement stopped; nothing was saved.")
        log.info("Measurement finished: %s %s", ev.state.value, ev.path or "")
        self.finished.emit(ev)

    # ------------------------------------------------------------------ state file
    def save_state(self) -> None:
        """Write the inputs to ``measure.json``."""
        if self.state_file is None:
            return
        data = {
            "version": 1,
            "mode": self.control.current_mode(),
            "repeats": self.control.repeats.value(),
            "frequency_hz": self.frequency.value(),
            "settings": self.instrument_settings.state(),
            "frequency_scan": self.freqscan.state(),
            "parameter_scan": self.paramscan.state(),
            "hop": self.hop.state(),
            "sequence": self.sequence.state(),
            "scope": self.scope.state(),
            "spectrum": self.spectrum.state(),
            "sweep_s": self.sweep_s,
        }
        try:
            self.state_file.parent.mkdir(parents=True, exist_ok=True)
            self.state_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except OSError as exc:
            log.warning("measure.json cannot be written: %s", exc)

    def restore_state(self) -> None:
        """Read ``measure.json`` (missing or damaged file: defaults)."""
        if self.state_file is None or not self.state_file.exists():
            return
        try:
            data = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("measure.json cannot be read: %s", exc)
            return
        if not isinstance(data, dict):
            return
        parts: tuple[tuple[str, Any], ...] = (
            ("settings", self.instrument_settings),
            ("frequency_scan", self.freqscan),
            ("parameter_scan", self.paramscan),
            ("hop", self.hop),
            ("sequence", self.sequence),
            ("scope", self.scope),
            ("spectrum", self.spectrum),
        )
        for key, widget in parts:
            if isinstance(data.get(key), dict):
                try:
                    widget.restore(data[key])
                except (ValueError, TypeError, KeyError) as exc:
                    log.warning("measure.json: %s cannot be restored: %s", key, exc)
        if isinstance(data.get("mode"), str):
            self.control.set_mode(data["mode"])
        if isinstance(data.get("repeats"), int):
            self.control.repeats.setValue(data["repeats"])
        if isinstance(data.get("frequency_hz"), int | float):
            self.frequency.set_value(float(data["frequency_hz"]))
        if isinstance(data.get("sweep_s"), int | float) and data["sweep_s"] > 0:
            self.sweep_s = float(data["sweep_s"])
            for area in (self.freqscan, self.paramscan, self.hop, self.sequence):
                area.sweep_s = self.sweep_s
                area.update_preview()
