"""FBG as a sensor: peak shift → temperature or strain through a calibration per grating.

* **Model**: λ − λ₀ = K₁·x + K₂·x² with x = value − value₀ (temperature in °C or strain in µε);
  K₂ = 0 is the usual straight line. Backwards the root next to the straight line is used.
* **Typical sensitivity** (silica fiber around 1550 nm, no coating): temperature
  K₁ = 6.67·10⁻⁶/°C · λ₀ (10.3 pm/°C at 1550 nm), strain K₁ = 0.78·10⁻⁶/µε · λ₀ (1.21 pm/µε);
  Kersey et al., J. Lightwave Technol. 15 (1997) 1442. Real gratings differ by several
  percent (coating, mounting), so a calibration of the own grating is always better.
* **Calibration fit**: least squares through known values and measured wavelengths, straight
  line or parabola; λ₀ is the fitted wavelength at value₀.
* **Limits**: one grating cannot tell temperature and strain apart (1 °C looks like ≈ 8.6 µε),
  so the other quantity must be constant.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass, fields
from typing import Any

import numpy as np
import numpy.typing as npt

__all__ = [
    "QUANTITY_UNITS",
    "Calibration",
    "assign_calibrations",
    "fit_calibration",
    "typical_sensitivity_pm",
]

FloatArray = npt.NDArray[np.float64]

QUANTITY_UNITS = {"temperature": "°C", "strain": "µε"}
RELATIVE_SENSITIVITY = {"temperature": 6.67e-6, "strain": 0.78e-6}
MATCH_NM = 2.0


def typical_sensitivity_pm(wavelength_nm: float, quantity: str) -> float:
    """Typical K₁ in pm per °C or per µε for a grating at this wavelength."""
    return RELATIVE_SENSITIVITY[quantity] * wavelength_nm * 1e3


@dataclass
class Calibration:
    """Calibration of one grating.

    Attributes:
        centre_nm: Wavelength by which the grating is recognised (nearest within 2 nm).
        quantity: ``"temperature"`` or ``"strain"``.
        k1_pm: Sensitivity in pm per unit.
        k2_pm: Quadratic term in pm per unit².
        lambda0_nm: Reference wavelength; ``None`` = first sweep with this grating.
        value0: Temperature or strain at the reference wavelength.
        k1_err_pm: 1σ of the sensitivity from a calibration fit.
        rms_pm: Residual of the calibration fit.
        source: ``"typical"``, ``"manual"`` or ``"fit"``.
    """

    centre_nm: float
    quantity: str = "temperature"
    k1_pm: float = 10.3
    k2_pm: float = 0.0
    lambda0_nm: float | None = None
    value0: float = 0.0
    k1_err_pm: float | None = None
    rms_pm: float | None = None
    source: str = "manual"

    @classmethod
    def typical(cls, centre_nm: float, quantity: str = "temperature") -> Calibration:
        """Typical values of a bare silica fiber; the result is the change since λ₀."""
        return cls(
            centre_nm,
            quantity,
            round(typical_sensitivity_pm(centre_nm, quantity), 3),
            source="typical",
        )

    @property
    def unit(self) -> str:
        """°C or µε."""
        return QUANTITY_UNITS[self.quantity]

    def values(self, wavelength_nm: npt.ArrayLike, lambda0_nm: float | None = None) -> FloatArray:
        """Temperature or strain for measured wavelengths (NaN outside the model).

        Args:
            wavelength_nm: Measured wavelengths.
            lambda0_nm: Reference wavelength if the calibration has none.

        Raises:
            ValueError: Without a sensitivity or a reference wavelength.
        """
        ref = self.lambda0_nm if self.lambda0_nm is not None else lambda0_nm
        if ref is None:
            raise ValueError("no reference wavelength")
        if self.k1_pm == 0:
            raise ValueError("the sensitivity must not be 0")
        shift = (np.asarray(wavelength_nm, dtype=float) - ref) * 1e3
        disc = self.k1_pm**2 + 4 * self.k2_pm * shift
        with np.errstate(invalid="ignore"):
            root = np.sqrt(np.where(disc >= 0, disc, np.nan))
        # stable form of (-K1 + sqrt(disc)) / (2 K2); equals shift / K1 for K2 = 0
        x = 2 * shift / (self.k1_pm + math.copysign(1.0, self.k1_pm) * root)
        return np.asarray(self.value0 + x, dtype=float)

    def wavelength(self, value: float, lambda0_nm: float | None = None) -> float:
        """Wavelength expected at a value (the model forwards)."""
        ref = self.lambda0_nm if self.lambda0_nm is not None else lambda0_nm
        if ref is None:
            raise ValueError("no reference wavelength")
        x = value - self.value0
        return ref + (self.k1_pm * x + self.k2_pm * x * x) * 1e-3

    def to_dict(self) -> dict[str, Any]:
        """JSON-compatible dictionary."""
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Calibration:
        """Create from :meth:`to_dict` (unknown keys ignored).

        Raises:
            ValueError: If a value is missing or wrong.
        """
        known = {f.name for f in fields(cls)}
        try:
            args: dict[str, Any] = {
                k: v if v is None or k in ("quantity", "source") else float(v)
                for k, v in data.items()
                if k in known
            }
            c = cls(**args)
        except TypeError as exc:
            raise ValueError(f"invalid calibration: {exc}") from None
        if c.quantity not in QUANTITY_UNITS or not c.k1_pm:
            raise ValueError("invalid calibration")
        return c


def fit_calibration(
    values: Sequence[float],
    wavelengths_nm: Sequence[float],
    quantity: str = "temperature",
    order: int = 1,
) -> Calibration:
    """Calibration from known values and the wavelengths measured there.

    value₀ is the first known value, so λ₀ is the fitted wavelength at the start.

    Raises:
        ValueError: With too few different values or no dependence on them.
    """
    if order not in (1, 2):
        raise ValueError("order must be 1 (straight line) or 2 (parabola)")
    v = np.asarray(values, dtype=float)
    w = np.asarray(wavelengths_nm, dtype=float)
    ok = np.isfinite(v) & np.isfinite(w)
    v, w = v[ok], w[ok]
    if np.unique(v).size < order + 1:
        raise ValueError(f"at least {order + 1} different known values are needed")
    v0, w0 = float(v[0]), float(np.mean(w))
    x, y = v - v0, (w - w0) * 1e3
    coef = np.polyfit(x, y, order)
    k1 = float(coef[-2])
    if k1 == 0:
        raise ValueError("the wavelength does not depend on the value")
    resid = y - np.polyval(coef, x)
    dof = x.size - (order + 1)
    err = None
    if dof > 0:
        a = np.vander(x, order + 1)
        cov = np.linalg.inv(a.T @ a) * float(resid @ resid) / dof
        err = float(np.sqrt(cov[-2, -2]))
    return Calibration(
        centre_nm=round(w0, 3),
        quantity=quantity,
        k1_pm=k1,
        k2_pm=float(coef[0]) if order == 2 else 0.0,
        lambda0_nm=w0 + float(coef[-1]) * 1e-3,
        value0=v0,
        k1_err_pm=err,
        rms_pm=float(np.sqrt(np.mean(resid**2))),
        source="fit",
    )


def assign_calibrations(
    calibrations: Sequence[Calibration],
    wavelengths_nm: Sequence[float],
    tolerance_nm: float = MATCH_NM,
) -> list[Calibration | None]:
    """Calibration of every grating: nearest pairs first, each calibration used only once."""
    out: list[Calibration | None] = [None] * len(wavelengths_nm)
    used: set[int] = set()
    pairs = sorted(
        (abs(c.centre_nm - w), a, b)
        for a, c in enumerate(calibrations)
        for b, w in enumerate(wavelengths_nm)
    )
    for dist, a, b in pairs:
        if dist <= tolerance_nm and a not in used and out[b] is None:
            out[b] = calibrations[a]
            used.add(a)
    return out
