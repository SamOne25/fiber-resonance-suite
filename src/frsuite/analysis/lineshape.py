"""Line shapes (Gaussian, Lorentzian, sech²), widths at arbitrary levels and shape fits.

Width of a peak at a level ``f`` (fraction of the peak height above the baseline):

=========== ======================================== =====================================
Shape       Profile                                  Full width at fraction f
=========== ======================================== =====================================
Gaussian    A·exp(−x² / (2σ²))                       2σ·√(2 ln(1/f))
Lorentzian  A / (1 + (x/γ)²)   (γ = half width)      2γ·√(1/f − 1)
sech²       A·sech²(x/T)                             2T·arccosh(1/√f)
=========== ======================================== =====================================

For f = 0.5 these give FWHM = 2.3548σ, 2γ and 1.7627T.

Level names accepted by :func:`level_fraction`: ``"fwhm"``/``"50%"`` (0.5), ``"-3dB"``
(10^(−0.3) = 0.501, practically the same as 50 %), ``"-10dB"`` (0.1), ``"1/e2"`` (e^−2 = 0.135),
any ``"<n>%"``, ``"<n>dB"`` (number of dB below the peak, sign ignored) or a number in (0, 1).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy.optimize import curve_fit

__all__ = [
    "SHAPES",
    "ShapeFit",
    "fit_shape",
    "level_fraction",
    "shape_profile",
    "shape_width",
]

FloatArray = npt.NDArray[np.float64]
SHAPES = ("gaussian", "lorentzian", "sech2")


def level_fraction(level: str | float) -> float:
    """Convert a level description to a fraction of the peak height in (0, 1).

    Raises:
        ValueError: For unknown or out-of-range levels.
    """
    if isinstance(level, int | float):
        f = float(level)
    else:
        s = level.strip().lower().replace(" ", "")
        named = {
            "fwhm": 0.5,
            "1/e2": math.exp(-2.0),
            "1/e^2": math.exp(-2.0),
            "1/e": math.exp(-1.0),
        }
        if s in named:
            f = named[s]
        elif m := re.fullmatch(r"([-+]?\d+(?:\.\d+)?)%", s):
            f = float(m.group(1)) / 100.0
        elif m := re.fullmatch(r"([-+]?\d+(?:\.\d+)?)db", s):
            f = 10.0 ** (-abs(float(m.group(1))) / 10.0)
        else:
            raise ValueError(f"Unknown level '{level}'.")
    if not 0.0 < f < 1.0:
        raise ValueError(f"Level must be between 0 and 1 (got {f}).")
    return f


def shape_width(shape: str, scale: float, fraction: float = 0.5) -> float:
    """Full width at ``fraction`` of the peak for a shape with the given scale.

    The scale is σ (Gaussian), γ (Lorentzian, half width at half maximum) or T (sech²).
    """
    if shape == "gaussian":
        return 2.0 * scale * math.sqrt(2.0 * math.log(1.0 / fraction))
    if shape == "lorentzian":
        return 2.0 * scale * math.sqrt(1.0 / fraction - 1.0)
    if shape == "sech2":
        return 2.0 * scale * math.acosh(1.0 / math.sqrt(fraction))
    raise ValueError(f"Unknown shape '{shape}'.")


def shape_profile(shape: str, x: FloatArray, amp: float, x0: float, scale: float) -> FloatArray:
    """Evaluate a peak shape (without baseline)."""
    u: FloatArray = (np.asarray(x, dtype=float) - x0) / scale
    y: FloatArray
    if shape == "gaussian":
        y = amp * np.exp(-0.5 * u**2)
    elif shape == "lorentzian":
        y = amp / (1.0 + u**2)
    elif shape == "sech2":
        y = amp / np.cosh(np.clip(u, -350, 350)) ** 2
    else:
        raise ValueError(f"Unknown shape '{shape}'.")
    return y


@dataclass
class ShapeFit:
    """Result of :func:`fit_shape` (least squares in linear power).

    Attributes:
        shape: Fitted shape.
        x0: Centre; ``x0_err``: its 1σ uncertainty.
        amp: Peak height above the baseline.
        scale: σ, γ or T (see module docstring); ``scale_err``: 1σ uncertainty.
        n_points: Number of points used.
    """

    shape: str
    x0: float
    x0_err: float | None
    amp: float
    scale: float
    scale_err: float | None
    n_points: int

    def width(self, fraction: float = 0.5) -> float:
        """Full width at ``fraction`` of the fitted peak."""
        return shape_width(self.shape, self.scale, fraction)


def fit_shape(
    x: npt.ArrayLike,
    y: npt.ArrayLike,
    shape: str,
    *,
    fit_fraction: float = 0.1,
) -> ShapeFit:
    """Fit a peak shape to baseline-free linear data (least squares, scipy ``curve_fit``).

    Uses the contiguous points around the maximum that lie above ``fit_fraction`` of the
    maximum (default 10 %), so the wings far in the noise do not dominate.

    Raises:
        ValueError: If fewer than 4 points are available or the fit does not converge.
    """
    if shape not in SHAPES:
        raise ValueError(f"Unknown shape '{shape}'.")
    xa = np.asarray(x, dtype=float)
    ya = np.asarray(y, dtype=float)
    ok = np.isfinite(xa) & np.isfinite(ya)
    xa, ya = xa[ok], ya[ok]
    if xa.size < 4:
        raise ValueError("fewer than 4 points")
    i = int(np.argmax(ya))
    amp0 = float(ya[i])
    if not amp0 > 0:
        raise ValueError("no positive peak")
    lo, hi = i, i
    while lo > 0 and ya[lo - 1] > fit_fraction * amp0:
        lo -= 1
    while hi < ya.size - 1 and ya[hi + 1] > fit_fraction * amp0:
        hi += 1
    lo, hi = max(lo - 1, 0), min(hi + 1, ya.size - 1)
    xs, ys = xa[lo : hi + 1], ya[lo : hi + 1]
    if xs.size < 4:
        raise ValueError(f"only {xs.size} points in the peak")
    half = np.where(ys >= 0.5 * amp0)[0]
    fwhm0 = max(float(xs[half[-1]] - xs[half[0]]), float(np.mean(np.diff(xs))))
    scale0 = fwhm0 / shape_width(shape, 1.0, 0.5)

    def model(xx: FloatArray, amp: float, x0: float, scale: float) -> FloatArray:
        return shape_profile(shape, xx, amp, x0, scale)

    try:
        popt, pcov = curve_fit(model, xs, ys, p0=[amp0, float(xa[i]), scale0], maxfev=5000)
    except (RuntimeError, ValueError) as exc:
        raise ValueError(f"{shape} fit did not converge: {exc}") from exc
    amp, x0, scale = (float(v) for v in popt)
    scale = abs(scale)
    err = np.sqrt(np.clip(np.diag(pcov), 0, None)) if np.all(np.isfinite(pcov)) else None
    return ShapeFit(
        shape,
        x0,
        float(err[1]) if err is not None else None,
        amp,
        scale,
        float(err[2]) if err is not None else None,
        int(xs.size),
    )
