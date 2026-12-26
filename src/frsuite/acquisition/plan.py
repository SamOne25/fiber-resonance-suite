"""Measurement plans: what a measurement does, step by step.

A plan is pure data (no instruments, no threads). It produces a sequence of :class:`Step`
objects; the engine executes them. Plans are stored in the metadata (``meta.plan``) so that
a measurement can be resumed after a crash and is fully documented.

Settings in a step are grouped by role and use the keys of the profile actions without
``set_``, e.g. ``{"osa": {"resolution": 0.03}, "generator": {"frequency": 2000.32}}``.
``None`` means "keep the current value" (nothing is sent). Manual parameters (e.g. the
supply voltage) are in ``Step.manual``: a number asks the user to set it, ``None`` asks
whether it has changed (decision C3).

Frequencies are generated from integers (``start + i·step``, rounded to 1 µHz), so
values like ``3999.639999999999`` (old program, F14) cannot occur.
"""

from __future__ import annotations

import itertools
import math
import string
import threading
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from typing import Any, ClassVar

import numpy as np

from frsuite.core.model import MeasurementMode

__all__ = [
    "MAX_HOP_FREQUENCIES",
    "AdaptiveScanPlan",
    "FoundPeak",
    "FrequencyScanPlan",
    "HopPlan",
    "LivePlan",
    "ParamRow",
    "ParameterScanPlan",
    "Plan",
    "PlanError",
    "SingleSweepPlan",
    "Step",
    "find_windows",
    "frequency_list",
    "plan_from_dict",
    "pulse_window_hz",
]

MAX_HOP_FREQUENCIES = 6
FREQUENCY_DECIMALS = 6
"""Frequencies are rounded to 1 µHz."""

Settings = dict[str, dict[str, Any]]


class PlanError(ValueError):
    """The plan is invalid; ``problems`` lists all problems found."""

    def __init__(self, problems: list[str]) -> None:
        """Create the error from a list of problems."""
        self.problems = problems
        super().__init__("; ".join(problems))


@dataclass
class Step:
    """One step of a plan = one sweep.

    Attributes:
        index: Position in the plan (0-based, deterministic; used to resume).
        settings: Instrument settings by role (``None`` values = keep).
        manual: Manual parameters (value = ask to set, ``None`` = ask whether changed).
        delay_s: Waiting time after the settings, before the sweep.
        note: Note stored with the sweep.
        label: Short description (e.g. ``"f = 200032 Hz"``, ``"hop B"``).
        round: Round number (hop) or repetition (other plans), 0-based.
        last_in_round: Last step of a round (hop: ask/wait after it).
    """

    index: int
    settings: Settings = field(default_factory=dict)
    manual: dict[str, float | None] = field(default_factory=dict)
    delay_s: float = 0.0
    note: str | None = None
    label: str | None = None
    round: int = 0
    last_in_round: bool = False


MAX_FREQUENCIES = 1_000_000
"""Most frequencies of a scan; more is a step that was typed in wrongly."""


def frequency_list(start_hz: float, stop_hz: float, step_hz: float) -> list[float]:
    """Exact list of frequencies from start to stop (inclusive) in steps of ``step_hz``.

    The direction follows start → stop (the sign of ``step_hz`` is ignored). Stop is included
    when it lies on the grid (tolerance 1e-6 steps); otherwise the list ends below it.
    """
    if not (math.isfinite(start_hz) and math.isfinite(stop_hz) and math.isfinite(step_hz)):
        raise PlanError(["frequencies must be finite numbers"])
    step = abs(step_hz)
    if step == 0:
        raise PlanError(["the frequency step must not be 0"])
    n = math.floor(abs(stop_hz - start_hz) / step + 1e-6) + 1
    if n > MAX_FREQUENCIES:  # before the list is built: it would block the program
        raise PlanError([f"{n} frequencies are too many (check the step size)"])
    sign = 1.0 if stop_hz >= start_hz else -1.0
    return [round(start_hz + sign * i * step, FREQUENCY_DECIMALS) for i in range(n)]


def _copy_settings(settings: Mapping[str, Mapping[str, Any]]) -> Settings:
    return {role: dict(values) for role, values in settings.items()}


def _check_settings(settings: Mapping[str, Any], where: str) -> list[str]:
    problems = []
    for role, values in settings.items():
        if not isinstance(values, Mapping):
            problems.append(f"{where}: settings of '{role}' must be a mapping")
    return problems


class Plan:
    """Base class of all plans."""

    mode: ClassVar[MeasurementMode]
    kind: ClassVar[str]
    saves: ClassVar[bool] = True
    dynamic: ClassVar[bool] = False
    """Later steps depend on measured results (see :meth:`observe`)."""

    def reset(self) -> None:
        """Forget observed results (called by the engine before a run)."""

    def observe(
        self, index: int, peak_dbm: float | None, wavelength_nm: float | None = None
    ) -> None:
        """Result of a measured step: raw peak (only used by dynamic plans)."""

    def summary(self) -> str | None:
        """What a dynamic plan has found so far (``None`` = nothing new to report)."""
        return None

    def validate(self) -> list[str]:
        """Return all problems of the plan (empty list = valid)."""
        return []

    def check(self) -> None:
        """Raise :class:`PlanError` if the plan is invalid."""
        problems = self.validate()
        if problems:
            raise PlanError(problems)

    def steps(self) -> Iterator[Step]:
        """Generate the steps (may be endless for live mode and endless hops)."""
        raise NotImplementedError

    @property
    def planned_steps(self) -> int | None:
        """Number of steps, ``None`` if endless."""
        raise NotImplementedError

    def to_dict(self) -> dict[str, Any]:
        """Plan as stored in ``meta.plan``."""
        raise NotImplementedError

    def estimate_s(self, sweep_s: float) -> float | None:
        """Rough duration for a given time per sweep (``None`` if endless)."""
        n = self.planned_steps
        if n is None:
            return None
        return n * sweep_s + sum(s.delay_s for s in self.steps())


@dataclass
class LivePlan(Plan):
    """Live mode: repeated sweeps, nothing is saved.

    While live mode runs, the GUI may change settings (e.g. the generator frequency) with
    :meth:`update`; the change is sent before the next sweep. This replaces the old program,
    which re-sent the frequency only every 10th round.
    """

    settings: Settings = field(default_factory=dict)
    interval_s: float = 0.0
    _pending: Settings = field(default_factory=dict, init=False, repr=False, compare=False)
    _lock: threading.Lock = field(
        default_factory=threading.Lock, init=False, repr=False, compare=False
    )

    mode: ClassVar[MeasurementMode] = MeasurementMode.LIVE
    kind: ClassVar[str] = "live"
    saves: ClassVar[bool] = False

    def validate(self) -> list[str]:
        problems = _check_settings(self.settings, "live")
        if self.interval_s < 0:
            problems.append("the interval must not be negative")
        return problems

    def update(self, role: str, key: str, value: Any) -> None:
        """Send ``value`` to ``role.key`` before the next sweep (thread-safe)."""
        with self._lock:
            self._pending.setdefault(role, {})[key] = value

    def _take_pending(self) -> Settings:
        with self._lock:
            pending, self._pending = self._pending, {}
        return pending

    def steps(self) -> Iterator[Step]:
        for i in itertools.count():
            settings = _copy_settings(self.settings) if i == 0 else {}
            for role, values in self._take_pending().items():
                settings.setdefault(role, {}).update(values)
            yield Step(i, settings, delay_s=self.interval_s if i else 0.0, round=i)

    @property
    def planned_steps(self) -> int | None:
        return None

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "settings": self.settings, "interval_s": self.interval_s}


@dataclass
class SingleSweepPlan(Plan):
    """One sweep (or a few repetitions) with fixed settings."""

    settings: Settings = field(default_factory=dict)
    repeats: int = 1
    note: str | None = None

    mode: ClassVar[MeasurementMode] = MeasurementMode.SINGLE_SWEEP
    kind: ClassVar[str] = "single_sweep"

    def validate(self) -> list[str]:
        problems = _check_settings(self.settings, "single sweep")
        if self.repeats < 1:
            problems.append("at least one sweep is needed")
        return problems

    def steps(self) -> Iterator[Step]:
        for i in range(self.repeats):
            settings = _copy_settings(self.settings) if i == 0 else {}
            yield Step(i, settings, note=self.note, round=i)

    @property
    def planned_steps(self) -> int:
        return self.repeats

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "settings": self.settings,
            "repeats": self.repeats,
            "note": self.note,
        }


@dataclass
class FrequencyScanPlan(Plan):
    """Frequency scan from start to stop in fixed steps.

    Attributes:
        start_hz: First frequency.
        stop_hz: Last frequency (included if on the grid).
        step_hz: Step size.
        settings: Settings sent before the first step (OSA, generator pulse width …).
        repeats: Sweeps per frequency.
    """

    start_hz: float = 0.0
    stop_hz: float = 0.0
    step_hz: float = 1.0
    settings: Settings = field(default_factory=dict)
    repeats: int = 1

    mode: ClassVar[MeasurementMode] = MeasurementMode.FREQUENCY_SCAN
    kind: ClassVar[str] = "frequency_scan"

    @property
    def frequencies_hz(self) -> list[float]:
        """All frequencies of the scan."""
        return frequency_list(self.start_hz, self.stop_hz, self.step_hz)

    def validate(self) -> list[str]:
        problems = _check_settings(self.settings, "frequency scan")
        if self.start_hz <= 0 or self.stop_hz <= 0:
            problems.append("start and stop frequency must be positive")
        if self.step_hz == 0:
            problems.append("the frequency step must not be 0")
        elif self.start_hz > 0 and self.stop_hz > 0:
            try:
                _ = self.frequencies_hz
            except PlanError as exc:
                problems.extend(exc.problems)
        if self.repeats < 1:
            problems.append("at least one sweep per frequency is needed")
        return problems

    def steps(self) -> Iterator[Step]:
        index = 0
        for f in self.frequencies_hz:
            for r in range(self.repeats):
                settings = _copy_settings(self.settings) if index == 0 else {}
                settings.setdefault("generator", {})["frequency"] = f
                yield Step(index, settings, label=f"f = {f:.6g} Hz", round=r)
                index += 1

    @property
    def planned_steps(self) -> int:
        return len(self.frequencies_hz) * self.repeats

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "start_hz": self.start_hz,
            "stop_hz": self.stop_hz,
            "step_hz": self.step_hz,
            "frequencies_hz": self.frequencies_hz,
            "repeats": self.repeats,
            "settings": self.settings,
        }


def find_windows(
    frequencies_hz: Sequence[float],
    levels_dbm: Sequence[float | None],
    threshold_db: float,
    margin_hz: float,
) -> tuple[list[tuple[float, float]], float | None]:
    """Frequency windows in which the peak level rises above the background.

    The background is the 25 % quantile of all levels, so up to three quarters of the scan may
    lase. Every point at least ``threshold_db`` above it opens a window of ±``margin_hz``;
    overlapping windows are merged.

    Args:
        frequencies_hz: Frequencies of the coarse scan.
        levels_dbm: Peak level per frequency (``None`` = not measured).
        threshold_db: Height above the background.
        margin_hz: Widening on both sides.

    Returns:
        ``(windows, threshold level in dBm)``; no windows and ``None`` without any level.
    """
    points = [(f, v) for f, v in zip(frequencies_hz, levels_dbm, strict=True) if v is not None]
    if not points:
        return [], None
    limit = float(np.quantile([v for _f, v in points], 0.25)) + threshold_db
    lo, hi = min(frequencies_hz), max(frequencies_hz)
    windows = _join([f for f, v in points if v >= limit], margin_hz)
    return [(max(lo, a), min(hi, b)) for a, b in windows], limit


def _join(frequencies_hz: Sequence[float], margin_hz: float) -> list[tuple[float, float]]:
    """Ranges of ±``margin_hz`` around the frequencies, overlapping ones merged."""
    out: list[tuple[float, float]] = []
    for f in sorted(frequencies_hz):
        a, b = f - margin_hz, f + margin_hz
        if out and a <= out[-1][1]:
            out[-1] = (out[-1][0], b)
        else:
            out.append((a, b))
    return out


def pulse_window_hz(frequency_hz: float, pulse_s: float, fundamental_hz: float) -> float:
    """Frequency change that shifts the returning pulse by one pulse width: τ·f·f₀.

    After one round trip the next gate opens n/f later (n = f/f₀), so a change δf shifts it by
    n·δf/f² = δf/(f·f₀). A resonance can therefore reach at most ±τ·f·f₀; how much of this lases
    depends on the gain.
    """
    return pulse_s * frequency_hz * fundamental_hz


@dataclass
class FoundPeak:
    """A resonance found by the adaptive scan (strongest point of one line in one window)."""

    frequency_hz: float
    peak_dbm: float
    wavelength_nm: float | None
    from_hz: float
    to_hz: float

    def text(self) -> str:
        """Short description."""
        line = "" if self.wavelength_nm is None else f"{self.wavelength_nm:.3f} nm at "
        return f"{line}{self.frequency_hz:.9g} Hz ({self.peak_dbm:.1f} dBm)"


Point = tuple[float, float, float | None]
"""``(frequency, peak level, peak wavelength)`` of one frequency."""

LINE_GAP_NM = 0.3
"""Peaks of one window further apart than this belong to different lines."""


def _find_peaks(
    points: Sequence[Point], windows: Sequence[tuple[float, float]], limit_dbm: float
) -> list[FoundPeak]:
    out = []
    for a, b in windows:
        inside = [p for p in points if a <= p[0] <= b and p[1] >= limit_dbm]
        inside.sort(key=lambda p: (p[2] is None, p[2] or 0.0))
        lines: list[list[Point]] = []
        for p in inside:
            last = lines[-1][-1][2] if lines else None
            if last is not None and p[2] is not None and p[2] - last > LINE_GAP_NM:
                lines.append([p])
            elif lines:
                lines[-1].append(p)
            else:
                lines.append([p])
        for line in lines:
            best = max(line, key=lambda p: p[1])
            freqs = [p[0] for p in line]
            out.append(FoundPeak(best[0], best[1], best[2], min(freqs), max(freqs)))
    return sorted(out, key=lambda p: p.frequency_hz)


@dataclass
class AdaptiveScanPlan(FrequencyScanPlan):
    """Frequency scan in several passes: coarse over the whole range, then finer in the windows.

    The first pass uses ``step_hz``. From its peak levels :func:`find_windows` determines where
    the laser lases; only there the next pass measures. After ``passes`` further passes the step
    is ``fine_step_hz``; the steps in between are spaced geometrically.

    With ``pulse_start_s`` and ``pulse_end_s`` the pulse gets shorter from pass to pass as well.
    A long pulse makes the windows wide, so that a coarse step does not miss any; a short pulse
    makes them narrow and separates neighbouring gratings. If nothing lases any more with a
    shorter pulse, the search ends and the last pass with a window counts.

    Without pulses all passes are measured under the same conditions: frequencies measured
    before are left out. The result is stored as one normal frequency scan.

    The step index of a frequency is its position in the complete grid of its pass. It does not
    depend on the windows found, so an interrupted scan is resumed correctly.

    Attributes:
        fine_step_hz: Step size of the last pass.
        threshold_db: Height above the background that counts as lasing.
        margin_steps: Widening of every window on both sides in steps of the previous pass.
        passes: Number of passes after the coarse one.
        pulse_start_s: Pulse width of the coarse pass (``None`` = keep).
        pulse_end_s: Pulse width of the last pass (``None`` = keep).
    """

    fine_step_hz: float = 0.1
    threshold_db: float = 6.0
    margin_steps: float = 1.0
    passes: int = 1
    pulse_start_s: float | None = None
    pulse_end_s: float | None = None
    _seen: list[dict[int, tuple[float, float | None]]] = field(
        default_factory=list, init=False, repr=False, compare=False
    )
    _grids: list[list[float]] | None = field(default=None, init=False, repr=False, compare=False)
    _chosen: list[list[tuple[int, float]]] = field(
        default_factory=list, init=False, repr=False, compare=False
    )
    windows: list[list[tuple[float, float]]] = field(
        default_factory=list, init=False, compare=False
    )
    """Windows found in every finished pass."""
    limits_dbm: list[float | None] = field(default_factory=list, init=False, compare=False)
    found: list[FoundPeak] | None = field(default=None, init=False, compare=False)
    """Result (``None`` until the scan is finished)."""

    dynamic: ClassVar[bool] = True

    def reset(self) -> None:
        self._seen = [{} for _ in range(self.passes + 1)]
        self._grids = None
        self._chosen = []
        self.windows = []
        self.limits_dbm = []
        self.found = None

    # -- passes
    def _between(self, first: float, last: float, k: int) -> float:
        return float(first * (last / first) ** (k / self.passes)) if k < self.passes else last

    def step_of(self, k: int) -> float:
        """Step of pass ``k`` (0 = coarse)."""
        size = self._between(abs(self.step_hz), self.fine_step_hz, k)
        return size if 0 < k == self.passes else float(f"{size:.3g}") if k else self.step_hz

    def pulse_of(self, k: int) -> float | None:
        """Pulse width of pass ``k`` in s (``None`` = keep)."""
        if self.pulse_start_s is None or self.pulse_end_s is None:
            return None
        return float(f"{self._between(self.pulse_start_s, self.pulse_end_s, k):.4g}")

    def _grid(self, k: int) -> list[float]:
        if self._grids is None:
            self._grids = [
                self.frequencies_hz,
                *(
                    frequency_list(self.start_hz, self.stop_hz, self.step_of(i))
                    for i in range(1, self.passes + 1)
                ),
            ]
        return self._grids[k]

    def observe(
        self, index: int, peak_dbm: float | None, wavelength_nm: float | None = None
    ) -> None:
        k = index // self.repeats
        for p in range(self.passes + 1):
            n = len(self._grid(p))
            if k < n:
                old = self._seen[p].get(k)
                if peak_dbm is not None and (old is None or peak_dbm > old[0]):
                    self._seen[p][k] = (peak_dbm, wavelength_nm)
                return
            k -= n

    def validate(self) -> list[str]:
        problems = super().validate()
        if problems:
            return problems
        if not self.fine_step_hz > 0:
            problems.append("the fine step must be positive")
        elif self.fine_step_hz >= abs(self.step_hz):
            problems.append("the fine step must be smaller than the coarse step")
        elif abs(self.stop_hz - self.start_hz) / self.fine_step_hz > 1_000_000:
            problems.append("the fine step gives too many frequencies")
        if len(self.frequencies_hz) < 4:
            problems.append("the coarse scan needs at least 4 frequencies")
        if not self.threshold_db > 0:
            problems.append("the threshold must be positive")
        if self.margin_steps < 0:
            problems.append("the margin must not be negative")
        if not 1 <= self.passes <= 6:
            problems.append("1 to 6 fine passes are possible")
        first, last = self.pulse_start_s, self.pulse_end_s
        if (first is None) != (last is None):
            problems.append("the search needs the first and the last pulse width")
        elif first is not None and last is not None:
            if not 0 < last < first:
                problems.append("the last pulse must be shorter than the first one")
            elif first * max(self.start_hz, self.stop_hz) >= 1:
                problems.append("the first pulse must be shorter than the period")
        return problems

    # -- evaluation
    def _points(self, k: int) -> list[Point]:
        """Best result per frequency of pass ``k`` (same pulse: of all passes up to ``k``)."""
        best: dict[float, tuple[float, float | None]] = {}
        for p in range(k + 1) if self.pulse_of(0) is None else (k,):
            grid = self._grid(p)
            best |= {grid[i]: value for i, value in self._seen[p].items()}
        return [(f, *best[f]) for f in sorted(best)]

    def _evaluate(self, k: int) -> bool:
        """Windows of the finished pass ``k``; returns False if nothing lases."""
        points = self._points(k)
        margin = self.margin_steps * abs(self.step_of(k))
        levels = [p[1] for p in points]
        freqs = [p[0] for p in points]
        windows, limit = find_windows(freqs, levels, self.threshold_db, margin)
        coarse = self.limits_dbm[0] if self.limits_dbm else None
        if limit is not None and coarse is not None and coarse < limit:
            # a finer pass sees mostly lasing points; the background of the coarse pass, measured
            # with at least the same pulse width, is an upper limit for its own background
            limit = coarse
            windows = _join([f for f, v in zip(freqs, levels, strict=True) if v >= limit], margin)
            windows = [(max(freqs[0], a), min(freqs[-1], b)) for a, b in windows]
        self.windows.append(windows)
        self.limits_dbm.append(limit)
        return bool(windows)

    def _finish(self) -> None:
        self.found = []
        for k in reversed(range(len(self.windows))):
            limit = self.limits_dbm[k]
            if self.windows[k] and limit is not None:
                self.found = _find_peaks(self._points(k), self.windows[k], limit)
                return

    def steps(self) -> Iterator[Step]:
        for step in super().steps():
            pulse = self.pulse_of(0)
            if step.index == 0 and pulse is not None:
                step.settings["generator"]["pulse_width"] = (pulse, "s")
            if pulse is not None:
                step.note = f"pass 1, pulse {pulse * 1e9:.4g} ns"
            yield step
        offset = len(self.frequencies_hz) * self.repeats
        for k in range(1, self.passes + 1):
            if not self._evaluate(k - 1):
                break
            pulse = self.pulse_of(k)
            measured = set() if pulse is not None else {p[0] for p in self._points(k - 1)}
            eps = 10.0**-FREQUENCY_DECIMALS
            chosen = [
                (i, f)
                for i, f in enumerate(self._grid(k))
                if f not in measured
                and any(a - eps <= f <= b + eps for a, b in self.windows[k - 1])
            ]
            self._chosen.append(chosen)
            for n, (i, f) in enumerate(chosen):
                for r in range(self.repeats):
                    generator: dict[str, Any] = {"frequency": f}
                    if pulse is not None and n == 0 and r == 0:
                        generator["pulse_width"] = (pulse, "s")
                    yield Step(
                        offset + i * self.repeats + r,
                        {"generator": generator},
                        note=None if pulse is None else f"pass {k + 1}, pulse {pulse * 1e9:.4g} ns",
                        label=f"fine f = {f:.9g} Hz",
                        round=r,
                    )
            offset += len(self._grid(k)) * self.repeats
        else:
            self._evaluate(self.passes)
        self._finish()

    @property
    def planned_steps(self) -> int:
        """Steps known so far; those of a finer pass are added when its windows are known."""
        return (len(self.frequencies_hz) + sum(map(len, self._chosen))) * self.repeats

    def _pulse_text(self, k: int) -> str:
        pulse = self.pulse_of(k)
        return "" if pulse is None else f", {pulse * 1e9:.4g} ns pulse"

    def summary(self) -> str | None:
        """What the last finished pass found (``None`` before)."""
        if not self.windows:
            return None
        if self.found is not None:
            if not self.found:
                return (
                    "Adaptive scan: no lasing window found in the coarse pass (threshold "
                    f"{self.threshold_db:g} dB above the background); there is no fine pass."
                )
            text = "; ".join(p.text() for p in self.found[:8])
            more = " …" if len(self.found) > 8 else ""
            last = max(k for k, w in enumerate(self.windows) if w)
            early = (
                f" Pass {last + 2}{self._pulse_text(last + 1)} no longer lased, so this is the "
                f"result of pass {last + 1}{self._pulse_text(last)}."
                if last + 1 < len(self.windows)
                else ""
            )
            return f"Adaptive scan: {len(self.found)} peak(s) found: {text}{more}.{early}"
        k = len(self.windows)
        if len(self._chosen) < k:
            return None
        windows = self.windows[-1]
        text = ", ".join(f"{a:.6f}–{b:.6f} Hz" for a, b in windows[:5])
        more = " …" if len(windows) > 5 else ""
        return (
            f"Adaptive scan, pass {k}{self._pulse_text(k - 1)}: {len(windows)} window(s) found "
            f"({text}{more}); {len(self._chosen[-1]) * self.repeats} fine sweeps follow"
            f"{self._pulse_text(k)}."
        )

    def to_dict(self) -> dict[str, Any]:
        data = super().to_dict()
        data["frequencies_hz"] = self.frequencies_hz + [f for c in self._chosen for _i, f in c]
        data["adaptive"] = {
            "fine_step_hz": self.fine_step_hz,
            "threshold_db": self.threshold_db,
            "margin_steps": self.margin_steps,
            "passes": self.passes,
            "pulse_start_s": self.pulse_start_s,
            "pulse_end_s": self.pulse_end_s,
            "windows_hz": [list(w) for w in self.windows[0]] if self.windows else None,
            "limit_dbm": self.limits_dbm[0] if self.limits_dbm else None,
            "results": [
                {
                    "step_hz": self.step_of(k),
                    "pulse_width_s": self.pulse_of(k),
                    "windows_hz": [list(w) for w in windows],
                    "limit_dbm": self.limits_dbm[k],
                }
                for k, windows in enumerate(self.windows)
            ],
            "found": None if self.found is None else [asdict(p) for p in self.found],
        }
        return data


@dataclass
class ParamRow:
    """One row of the parameter scan table.

    Attributes:
        values: Column → value; ``None`` (empty cell) = keep (instrument) or ask whether it
            changed (manual parameter).
        delay_s: Waiting time before the sweep of this row.
        note: Note stored with the sweep.
    """

    values: dict[str, Any] = field(default_factory=dict)
    delay_s: float = 0.0
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        """Row as stored in the plan."""
        return {"values": self.values, "delay_s": self.delay_s, "note": self.note}


@dataclass
class ParameterScanPlan(Plan):
    """Parameter scan: a table with one sweep per row (decision C3).

    Columns are ``"<role>.<key>"``, e.g. ``"osa.resolution"``, ``"generator.frequency"``,
    ``"manual.supply_voltage"``. Columns of the role ``manual`` are set by hand.
    """

    columns: list[str] = field(default_factory=list)
    rows: list[ParamRow] = field(default_factory=list)
    settings: Settings = field(default_factory=dict)
    repeats: int = 1

    mode: ClassVar[MeasurementMode] = MeasurementMode.PARAMETER_SCAN
    kind: ClassVar[str] = "parameter_scan"

    def validate(self) -> list[str]:
        problems = _check_settings(self.settings, "parameter scan")
        if not self.rows:
            problems.append("the table has no rows")
        if len(set(self.columns)) != len(self.columns):
            problems.append("columns must be unique")
        for col in self.columns:
            role, _, key = col.partition(".")
            if not role or not key:
                problems.append(f"column '{col}' must look like 'role.key'")
        for i, row in enumerate(self.rows, start=1):
            unknown = set(row.values) - set(self.columns)
            if unknown:
                problems.append(f"row {i}: unknown columns {sorted(unknown)}")
            if row.delay_s < 0:
                problems.append(f"row {i}: the delay must not be negative")
            for col, value in row.values.items():
                if isinstance(value, float) and not math.isfinite(value):
                    problems.append(f"row {i}, {col}: value is not a finite number")
        if self.repeats < 1:
            problems.append("at least one sweep per row is needed")
        return problems

    def steps(self) -> Iterator[Step]:
        index = 0
        for i, row in enumerate(self.rows):
            for r in range(self.repeats):
                settings: Settings = _copy_settings(self.settings) if index == 0 else {}
                manual: dict[str, float | None] = {}
                for col in self.columns:
                    role, _, key = col.partition(".")
                    value = row.values.get(col)
                    if role == "manual":
                        if r == 0:
                            manual[key] = value
                    elif value is not None and r == 0:
                        settings.setdefault(role, {})[key] = value
                yield Step(
                    index,
                    settings,
                    manual,
                    delay_s=row.delay_s if r == 0 else 0.0,
                    note=row.note,
                    label=f"row {i + 1}",
                    round=r,
                )
                index += 1

    @property
    def planned_steps(self) -> int:
        return len(self.rows) * self.repeats

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "columns": self.columns,
            "rows": [r.to_dict() for r in self.rows],
            "repeats": self.repeats,
            "settings": self.settings,
        }


@dataclass
class HopPlan(Plan):
    """Multi-frequency hop (decision C4): up to 6 frequencies in a free order.

    Attributes:
        frequencies_hz: The frequencies A, B, C … (at most 6).
        sequence: Order of one round as indices into ``frequencies_hz``; a frequency may
            appear several times (e.g. ``[0, 1, 0, 2]`` = A → B → A → C). Default: in order.
        rounds: Number of rounds; ``None`` = endless (until stopped).
        delay_s: Waiting time between rounds.
        ask_after_round: Ask after every round whether to continue.
        settings: Settings sent before the first step.
    """

    frequencies_hz: list[float] = field(default_factory=list)
    sequence: list[int] | None = None
    rounds: int | None = 1
    delay_s: float = 0.0
    ask_after_round: bool = False
    settings: Settings = field(default_factory=dict)

    mode: ClassVar[MeasurementMode] = MeasurementMode.MULTI_FREQUENCY_HOP
    kind: ClassVar[str] = "multi_frequency_hop"

    @property
    def order(self) -> list[int]:
        """Effective sequence of one round."""
        return list(self.sequence) if self.sequence else list(range(len(self.frequencies_hz)))

    @staticmethod
    def letter(i: int) -> str:
        """Name of frequency ``i`` (A, B, C …)."""
        return string.ascii_uppercase[i]

    def validate(self) -> list[str]:
        problems = _check_settings(self.settings, "frequency hop")
        n = len(self.frequencies_hz)
        if n < 1:
            problems.append("at least one frequency is needed")
        if n > MAX_HOP_FREQUENCIES:
            problems.append(f"at most {MAX_HOP_FREQUENCIES} frequencies are possible")
        if any(not (math.isfinite(f) and f > 0) for f in self.frequencies_hz):
            problems.append("frequencies must be positive")
        if self.sequence is not None:
            if not self.sequence:
                problems.append("the sequence is empty")
            bad = [i for i in self.sequence if not 0 <= i < n]
            if bad:
                problems.append(f"the sequence refers to unknown frequencies {bad}")
        if self.rounds is not None and self.rounds < 1:
            problems.append("at least one round is needed (or endless)")
        if self.delay_s < 0:
            problems.append("the delay must not be negative")
        return problems

    def steps(self) -> Iterator[Step]:
        order = self.order
        rounds = itertools.count() if self.rounds is None else range(self.rounds)
        index = 0
        for r in rounds:
            for pos, k in enumerate(order):
                settings = _copy_settings(self.settings) if index == 0 else {}
                f = round(self.frequencies_hz[k], FREQUENCY_DECIMALS)
                settings.setdefault("generator", {})["frequency"] = f
                yield Step(
                    index,
                    settings,
                    delay_s=self.delay_s if (pos == 0 and r > 0) else 0.0,
                    label=f"hop {self.letter(k)}",
                    round=r,
                    last_in_round=pos == len(order) - 1,
                )
                index += 1

    @property
    def planned_steps(self) -> int | None:
        return None if self.rounds is None else self.rounds * len(self.order)

    def to_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "frequencies_hz": [round(f, FREQUENCY_DECIMALS) for f in self.frequencies_hz],
            "sequence": self.order,
            "rounds": self.rounds,
            "delay_s": self.delay_s,
            "ask_after_round": self.ask_after_round,
            "settings": self.settings,
        }


def plan_from_dict(data: Mapping[str, Any]) -> Plan:
    """Rebuild a plan from ``meta.plan`` (used to resume a measurement).

    Raises:
        PlanError: Unknown or incomplete plan.
    """
    kind = data.get("kind")
    settings = _copy_settings(data.get("settings") or {})
    try:
        if kind == "live":
            return LivePlan(settings, float(data.get("interval_s", 0.0)))
        if kind == "single_sweep":
            return SingleSweepPlan(settings, int(data.get("repeats", 1)), data.get("note"))
        if kind == "frequency_scan":
            scan = (
                float(data["start_hz"]),
                float(data["stop_hz"]),
                float(data["step_hz"]),
                settings,
                int(data.get("repeats", 1)),
            )
            adaptive = data.get("adaptive")
            if adaptive:
                return AdaptiveScanPlan(
                    *scan,
                    float(adaptive["fine_step_hz"]),
                    float(adaptive["threshold_db"]),
                    float(adaptive["margin_steps"]),
                    int(adaptive.get("passes", 1)),
                    adaptive.get("pulse_start_s"),
                    adaptive.get("pulse_end_s"),
                )
            return FrequencyScanPlan(*scan)
        if kind == "parameter_scan":
            rows = [
                ParamRow(dict(r.get("values", {})), float(r.get("delay_s", 0.0)), r.get("note"))
                for r in data["rows"]
            ]
            return ParameterScanPlan(
                list(data["columns"]), rows, settings, int(data.get("repeats", 1))
            )
        if kind == "multi_frequency_hop":
            rounds = data.get("rounds")
            return HopPlan(
                [float(f) for f in data["frequencies_hz"]],
                [int(i) for i in data["sequence"]] if data.get("sequence") else None,
                None if rounds is None else int(rounds),
                float(data.get("delay_s", 0.0)),
                bool(data.get("ask_after_round", False)),
                settings,
            )
    except (KeyError, TypeError, ValueError) as exc:
        raise PlanError([f"incomplete '{kind}' plan: {exc}"]) from exc
    raise PlanError([f"unknown plan kind {kind!r}"])
