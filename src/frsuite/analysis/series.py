"""Series evaluations: multi-frequency hop grouping and trend fits.

Multi-frequency hop grouping
    Every sweep is assigned to the plan frequency closest to its generator frequency
    (relative tolerance, default 1e-6). Sweeps without a frequency are assigned by their
    position in the sequence (A, B, A, C, ...) and flagged. Legacy "TimeScan" files (two
    frequencies, strictly alternating) are handled the same way. This replaces the strict
    "odd sweeps = A, even sweeps = B" rule of the previous viewer.

Trend fits (x = e.g. supply voltage, y = e.g. line power)
    * ``linear``: y = a·x + b, threshold x_th = −b/a, σ(x_th) by error propagation
      J = (∂x/∂a, ∂x/∂b) = (b/a², −1/a), σ² = J·Cov·Jᵀ.
    * ``origin``: y = a·x, a = Σxy / Σx², σ_a = √(Σ(y − a·x)² / (n − 1) / Σx²).
    * ``power``:  y = c·x^b, straight line in log10-log10.
    * threshold: ``linear`` through the points above the kink of a scan, see
      :func:`fit_threshold`.
    R² = 1 − SS_res / SS_tot (for ``power`` in log space).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt

__all__ = ["HopGrouping", "TrendFit", "fit_threshold", "fit_trend", "group_hop_sweeps"]


@dataclass
class HopGrouping:
    """Assignment of sweeps to hop frequencies.

    Attributes:
        group: Index into the plan frequencies for every sweep (-1 = not assignable).
        round_index: Round number (0-based) of every sweep.
        by_position: True for sweeps assigned by sequence position (no usable frequency).
        warnings: Messages.
    """

    group: list[int]
    round_index: list[int]
    by_position: list[bool]
    warnings: list[str] = field(default_factory=list)

    def members(self, g: int) -> list[int]:
        """Sweep indices of group ``g``."""
        return [i for i, gi in enumerate(self.group) if gi == g]


def group_hop_sweeps(
    sweep_frequencies_hz: Sequence[float | None],
    plan_frequencies_hz: Sequence[float],
    sequence: Sequence[int] | None = None,
    rel_tolerance: float = 1e-6,
) -> HopGrouping:
    """Assign sweeps to the frequencies of a multi-frequency hop (see module docstring).

    Raises:
        ValueError: If no plan frequencies are given or the sequence refers to unknown ones.
    """
    if not plan_frequencies_hz:
        raise ValueError("no hop frequencies given")
    seq = list(sequence) if sequence else list(range(len(plan_frequencies_hz)))
    if any(not 0 <= s < len(plan_frequencies_hz) for s in seq):
        raise ValueError("sequence refers to an unknown frequency")
    plan = np.asarray(plan_frequencies_hz, dtype=float)
    group: list[int] = []
    rounds: list[int] = []
    pos: list[bool] = []
    n_unassigned = 0
    for i, f in enumerate(sweep_frequencies_hz):
        rounds.append(i // len(seq))
        expected = seq[i % len(seq)]
        if f is not None and np.isfinite(f):
            rel = np.abs(plan - float(f)) / np.abs(plan)
            j = int(np.argmin(rel))
            if rel[j] <= rel_tolerance:
                group.append(j)
                pos.append(False)
                continue
            n_unassigned += 1
            group.append(-1)
            pos.append(False)
            continue
        group.append(expected)
        pos.append(True)
    out = HopGrouping(group, rounds, pos)
    if any(pos):
        out.warnings.append(
            f"{sum(pos)} sweeps without frequency assigned by their position in the sequence"
        )
    if n_unassigned:
        out.warnings.append(f"{n_unassigned} sweeps match none of the hop frequencies")
    return out


@dataclass
class TrendFit:
    """Result of :func:`fit_trend`."""

    kind: str
    slope: float
    intercept: float
    r_squared: float
    n_points: int
    threshold: float | None = None
    threshold_err: float | None = None
    slope_err: float | None = None
    exponent: float | None = None
    exponent_err: float | None = None


def _r2(pred: npt.NDArray[np.float64], obs: npt.NDArray[np.float64]) -> float:
    ss_res = float(np.sum((obs - pred) ** 2))
    ss_tot = float(np.sum((obs - np.mean(obs)) ** 2))
    return 1.0 - ss_res / ss_tot if ss_tot > 0 else float("nan")


def fit_trend(
    x: npt.ArrayLike,
    y: npt.ArrayLike,
    kind: str = "linear",
    x_range: tuple[float | None, float | None] = (None, None),
) -> TrendFit:
    """Fit a trend (``linear`` with threshold, ``origin`` or ``power``) within ``x_range``.

    Raises:
        ValueError: If fewer than 2 usable points, all x equal, or an unknown kind.
    """
    xa = np.asarray(x, dtype=float)
    ya = np.asarray(y, dtype=float)
    m = np.isfinite(xa) & np.isfinite(ya)
    lo, hi = x_range
    if lo is not None:
        m &= xa >= lo
    if hi is not None:
        m &= xa <= hi
    xs, ys = xa[m], ya[m]
    if xs.size < 2:
        raise ValueError("fewer than 2 points in the fit range")
    if np.ptp(xs) == 0:
        raise ValueError("all x values are equal")
    if kind == "origin":
        a = float(np.sum(xs * ys) / np.sum(xs * xs))
        sig = float(np.sqrt(np.sum((ys - a * xs) ** 2) / max(xs.size - 1, 1) / np.sum(xs * xs)))
        return TrendFit("origin", a, 0.0, _r2(a * xs, ys), int(xs.size), slope_err=sig)
    if kind == "power":
        ok = (xs > 0) & (ys > 0)
        if ok.sum() < 2:
            raise ValueError("power law needs positive x and y")
        lx, ly = np.log10(xs[ok]), np.log10(ys[ok])
        if ok.sum() >= 4:
            (b, la), pcov = np.polyfit(lx, ly, 1, cov=True)
            b_err = float(np.sqrt(pcov[0, 0]))
        else:
            b, la = np.polyfit(lx, ly, 1)
            b_err = None
        return TrendFit(
            "power",
            float(10**la),
            0.0,
            _r2(b * lx + la, ly),
            int(ok.sum()),
            exponent=float(b),
            exponent_err=b_err,
        )
    if kind != "linear":
        raise ValueError(f"Unknown trend kind '{kind}'.")
    cov: npt.NDArray[np.float64] | None = None
    if xs.size >= 4:
        coef, cov = np.polyfit(xs, ys, 1, cov=True)
    else:
        coef = np.polyfit(xs, ys, 1)
    a, b = float(coef[0]), float(coef[1])
    th = th_err = None
    if a != 0:
        th = -b / a
        if cov is not None:
            jac = np.array([b / a**2, -1.0 / a])
            th_err = float(np.sqrt(max(float(jac @ cov @ jac), 0.0)))
    slope_err = float(np.sqrt(cov[0, 0])) if cov is not None else None
    return TrendFit("linear", a, b, _r2(a * xs + b, ys), int(xs.size), th, th_err, slope_err)


def _kink(xs: npt.NDArray[np.float64], ys: npt.NDArray[np.float64]) -> tuple[float, float, float]:
    """Constant background that turns into a straight line: (first x above, background, slope)."""
    steps = np.unique(xs)
    if steps.size < 4:
        raise ValueError("at least 4 different values are needed")
    best = (np.inf, float(steps[0]), 0.0, 0.0)
    for kink in np.linspace(steps[0], steps[-3], 400, endpoint=False):
        model = np.column_stack([np.maximum(0.0, xs - kink), np.ones_like(xs)])
        coef = np.linalg.lstsq(model, ys, rcond=None)[0]
        rest = float(np.sum((ys - model @ coef) ** 2))
        if rest < best[0]:
            best = (rest, float(kink), float(coef[0]), float(coef[1]))
    _rest, kink, slope, background = best
    if kink <= steps[0]:  # no value below the threshold
        return float(steps[0]), 0.0, slope
    return float(steps[steps > kink][0]), background, slope


def fit_threshold(
    x: npt.ArrayLike, y: npt.ArrayLike, x_range: tuple[float, float] | None = None
) -> tuple[TrendFit, tuple[float, float], float]:
    """Threshold of a laser from its output power (linear unit) over the pump.

    A constant background that turns into a straight line at x_k is fitted to all points (least
    squares over a grid of x_k). Without ``x_range`` the points above x_k are used for the straight
    line of the laser. The threshold is where this line meets the background (light below the
    threshold, e.g. ASE); without values below the threshold the background is zero.

    Returns:
        The linear fit (its threshold refers to the background), the first and last x used, and
        the background.

    Raises:
        ValueError: If there are too few points or the power does not rise.
    """
    xa, ya = np.asarray(x, dtype=float), np.asarray(y, dtype=float)
    ok = np.isfinite(xa) & np.isfinite(ya)
    xs, ys = xa[ok], ya[ok]
    try:
        first, background, slope = _kink(xs, ys)
    except ValueError:
        if x_range is None:
            raise
        first, background, slope = 0.0, 0.0, 0.0
    if x_range is None:
        if slope <= 0:
            raise ValueError("the power does not rise")
        x_range = (first, float(xs.max()))
    lo, hi = min(x_range), max(x_range)
    m = (xs >= lo) & (xs <= hi)
    if np.unique(xs[m]).size < 3:
        raise ValueError("fewer than 3 different values above the threshold")
    fit = fit_trend(xs, ys - background, "linear", (lo, hi))
    fit.intercept += background
    if fit.slope <= 0:
        raise ValueError("the power does not rise")
    return fit, (float(xs[m].min()), float(xs[m].max())), background
