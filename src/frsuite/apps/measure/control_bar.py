"""Control bar of the measurement: mode, start/pause/stop, state, progress, remaining time."""

from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QProgressBar,
    QPushButton,
    QSpinBox,
    QWidget,
)

from frsuite.acquisition.events import EngineState, Progress
from frsuite.gui_common.tooltips import set_tip

__all__ = ["MODES", "ControlBar", "format_duration"]

MODES: dict[str, str] = {
    "live": "Live",
    "single_sweep": "Single sweep",
    "frequency_scan": "Frequency scan",
    "parameter_scan": "Parameter scan",
    "multi_frequency_hop": "Frequency hop",
    "sequence": "Sequence (beta)",
}
"""Measurement modes: plan kind → label."""

_STATE_TEXT = {
    EngineState.IDLE: ("Ready", ""),
    EngineState.RUNNING: ("Measuring", "#1e6b30"),
    EngineState.PAUSED: ("Paused", "#8a5a00"),
    EngineState.STOPPING: ("Stopping ...", "#8a5a00"),
    EngineState.FINISHED: ("Ready", ""),
}


def format_duration(seconds: float | None) -> str:
    """``75`` → ``"1:15"``, ``3700`` → ``"1:01:40"``, ``None`` → ``"-"``."""
    if seconds is None or seconds != seconds or seconds < 0:
        return "-"
    s = round(seconds)
    h, rest = divmod(s, 3600)
    m, sec = divmod(rest, 60)
    return f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"


class ControlBar(QFrame):
    """Mode selection and the big start/pause/stop buttons."""

    start_clicked = Signal()
    pause_clicked = Signal()
    stop_clicked = Signal()
    mode_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        """Create the bar."""
        super().__init__(parent)
        self.setObjectName("ControlBar")
        self.setFrameShape(QFrame.Shape.StyledPanel)
        self.mode = QComboBox()
        for kind, label in MODES.items():
            self.mode.addItem(label, kind)
        self.mode.setCurrentIndex(1)
        set_tip(self.mode, "measure.mode")
        self.repeats = QSpinBox()
        self.repeats.setRange(1, 100000)
        self.repeats.setPrefix("× ")
        set_tip(self.repeats, "measure.repeats")
        self.start = QPushButton("▶ Start")
        self.pause = QPushButton("⏸ Pause")
        self.stop = QPushButton("■ Stop")
        for b in (self.start, self.pause, self.stop):
            b.setMinimumHeight(34)
            b.setMinimumWidth(96)
        self.start.setStyleSheet("font-weight: bold;")
        self.state = QLabel("Ready")
        self.state.setMinimumWidth(90)
        self.progress = QProgressBar()
        self.progress.setMinimumWidth(160)
        self.progress.setFormat("%v / %m")
        self.remaining = QLabel("")
        set_tip(self.remaining, "measure.remaining")
        self.demo = QLabel(" DEMO MODE - simulated instruments ")
        self.demo.setStyleSheet(
            "background: #fff4df; color: #8a5a00; border: 1px solid #8a5a00; "
            "border-radius: 3px; font-weight: bold;"
        )
        self.demo.setVisible(False)
        self.step = QLabel("")

        set_tip(self.start, "measure.start")
        set_tip(self.pause, "measure.pause")
        set_tip(self.stop, "measure.stop")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(6, 4, 6, 4)
        lay.addWidget(QLabel("Mode:"))
        lay.addWidget(self.mode)
        lay.addWidget(self.repeats)
        lay.addSpacing(10)
        lay.addWidget(self.start)
        lay.addWidget(self.pause)
        lay.addWidget(self.stop)
        lay.addSpacing(10)
        lay.addWidget(self.state)
        lay.addWidget(self.progress, 1)
        lay.addWidget(self.step)
        lay.addWidget(self.remaining)
        lay.addWidget(self.demo)

        self.start.clicked.connect(self.start_clicked)
        self.pause.clicked.connect(self.pause_clicked)
        self.stop.clicked.connect(self.stop_clicked)
        self.mode.currentIndexChanged.connect(self._mode_changed)
        self.set_state(EngineState.IDLE)
        self._mode_changed()

    def current_mode(self) -> str:
        """Plan kind of the selected mode."""
        return str(self.mode.currentData())

    def set_mode(self, kind: str) -> None:
        """Select a mode by plan kind."""
        idx = self.mode.findData(kind)
        if idx >= 0:
            self.mode.setCurrentIndex(idx)

    def _mode_changed(self) -> None:
        self.repeats.setVisible(self.current_mode() == "single_sweep")
        self.mode_changed.emit(self.current_mode())

    def set_state(self, state: EngineState) -> None:
        """Enable the buttons for a state."""
        text, color = _STATE_TEXT[state]
        self.state.setText(text)
        self.state.setStyleSheet(f"color: {color}; font-weight: bold;" if color else "")
        active = state in (EngineState.RUNNING, EngineState.PAUSED, EngineState.STOPPING)
        self.start.setEnabled(not active)
        self.mode.setEnabled(not active)
        self.repeats.setEnabled(not active)
        self.pause.setEnabled(state in (EngineState.RUNNING, EngineState.PAUSED))
        self.pause.setText("▶ Resume" if state is EngineState.PAUSED else "⏸ Pause")
        self.stop.setEnabled(state in (EngineState.RUNNING, EngineState.PAUSED))
        if not active:
            self.step.setText("")

    def set_progress(self, p: Progress | None) -> None:
        """Show progress (``None`` resets)."""
        if p is None:
            self.progress.setRange(0, 1)
            self.progress.setValue(0)
            self.progress.setFormat("%v / %m")
            self.remaining.setText("")
            return
        if p.planned is None:
            self.progress.setRange(0, 0)  # endless: busy indicator
            self.progress.setFormat(f"{p.done}")
            self.remaining.setText(format_duration(p.elapsed_s))
        else:
            self.progress.setRange(0, max(p.planned, 1))
            self.progress.setValue(min(p.done, p.planned))
            self.progress.setFormat("%v / %m")
            self.remaining.setText(
                f"{format_duration(p.elapsed_s)} / {format_duration(p.remaining_s)} left"
            )
        self.step.setText(p.step_label or "")
