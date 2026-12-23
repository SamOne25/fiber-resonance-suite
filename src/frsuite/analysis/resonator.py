"""Fiber resonator: frequency ↔ length, harmonics and dispersion correction.

Resonator types (decision E7). The light travels the fiber k times per round trip:

* ``linear``      (Fabry-Perot, back and forth): k = 2
* ``ring``        (closed loop): k = 1
* ``single_pass`` (one way):     k = 1

Time of flight and length:   ToF = 1 / f₀ ,   L = c₀ · ToF / (k · n_g) = c₀ / (k · n_g · f₀)

with c₀ = 299 792 458 m/s and the group index n_g (default 1.468). The generator frequency f may
be a harmonic: f = n · f₀.

Dispersion (first order). Light at λ ≠ λ_ref travels with a different group delay. Over the
effective length k · L_ref the delay changes by

    Δt = D · (k · L_ref) · (λ − λ_ref)        [D in ps/(nm·km), L in km, λ in nm → Δt in ps]

and the dispersion-corrected values are ToF_DS = ToF − Δt and L_DS = c₀ · ToF_DS / (k · n_g).
λ_ref is the wavelength at which n_g is valid (decision E8, default 1550 nm), not the OSA
centre wavelength.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

__all__ = [
    "ALLOWED_HARMONICS",
    "C0",
    "DEFAULT_GROUP_INDEX",
    "HarmonicEstimate",
    "ResonatorSettings",
    "dispersion_delay_s",
    "estimate_harmonic",
    "frequency_from_length",
    "length_from_frequency",
    "path_factor",
]

C0 = 299_792_458.0
DEFAULT_GROUP_INDEX = 1.468
ALLOWED_HARMONICS: tuple[int, ...] = (1, 2, 4, 8, 10, 16, 32, 64, 100, 128)
TOL_FROM_LENGTH = 0.03
TOL_FROM_REFERENCE = 0.002

_PATH_FACTORS = {"linear": 2.0, "ring": 1.0, "single_pass": 1.0}


def path_factor(resonator_type: str) -> float:
    """K = 2 for ``linear``, 1 for ``ring`` and ``single_pass``.

    Raises:
        ValueError: For unknown types.
    """
    try:
        return _PATH_FACTORS[resonator_type]
    except KeyError as exc:
        raise ValueError(f"Unknown resonator type '{resonator_type}'.") from exc


@dataclass
class ResonatorSettings:
    """Parameters of the fiber resonator (all adjustable in the GUI)."""

    group_index: float = DEFAULT_GROUP_INDEX
    resonator_type: str = "linear"
    reference_wavelength_nm: float = 1550.0
    dispersion_ps_nm_km: float = 17.0
    allowed_harmonics: tuple[int, ...] = ALLOWED_HARMONICS

    @property
    def k(self) -> float:
        """Path factor of the resonator type."""
        return path_factor(self.resonator_type)


def length_from_frequency(
    f_hz: npt.ArrayLike, group_index: float = DEFAULT_GROUP_INDEX, resonator_type: str = "linear"
) -> npt.NDArray[np.float64]:
    """L = c₀ / (k · n_g · f₀) in m (f₀ = fundamental frequency)."""
    f = np.asarray(f_hz, dtype=float)
    with np.errstate(divide="ignore", invalid="ignore"):
        return np.asarray(C0 / (path_factor(resonator_type) * group_index * f), dtype=float)


def frequency_from_length(
    length_m: npt.ArrayLike,
    group_index: float = DEFAULT_GROUP_INDEX,
    resonator_type: str = "linear",
) -> npt.NDArray[np.float64]:
    """f₀ = c₀ / (k · n_g · L) in Hz."""
    return length_from_frequency(length_m, group_index, resonator_type)  # same formula


def dispersion_delay_s(
    length_ref_m: npt.ArrayLike,
    wavelength_nm: npt.ArrayLike,
    settings: ResonatorSettings,
) -> npt.NDArray[np.float64]:
    """Δt = D · (k · L_ref) · (λ − λ_ref) in s (see module docstring)."""
    l_eff_km = settings.k * np.asarray(length_ref_m, dtype=float) / 1000.0
    dl = np.asarray(wavelength_nm, dtype=float) - settings.reference_wavelength_nm
    return np.asarray(settings.dispersion_ps_nm_km * l_eff_km * dl * 1e-12, dtype=float)


@dataclass
class HarmonicEstimate:
    """Assignment of a frequency to an allowed harmonic of the expected fundamental.

    Attributes:
        n: Allowed harmonic closest to f / f₀,ref (log distance).
        f0_hz: f / n.
        deviation: f₀ / f₀,ref − 1.
        ok: True if |deviation| ≤ tolerance.
        n_continuous: f / f₀,ref.
        n_integer: Nearest integer harmonic (e.g. 101 if no allowed one fits).
        f0_integer_hz: f / n_integer.
        f0_ref_hz: Expected fundamental frequency.
        tolerance: Tolerance used.
    """

    n: int
    f0_hz: float
    deviation: float
    ok: bool
    n_continuous: float
    n_integer: int
    f0_integer_hz: float
    f0_ref_hz: float
    tolerance: float


def estimate_harmonic(
    f_hz: float,
    f0_ref_hz: float,
    allowed: Sequence[int] = ALLOWED_HARMONICS,
    tolerance: float = TOL_FROM_LENGTH,
) -> HarmonicEstimate:
    """Assign f to the allowed harmonic n closest to f / f₀,ref in log distance.

    Tolerance: 3 % if f₀,ref comes from the (approximate) fiber length, 0.2 % if it is a
    measured reference frequency (values of the previous viewer).

    Raises:
        ValueError: For non-positive frequencies or an empty list of harmonics.
    """
    if not (f_hz > 0 and f0_ref_hz > 0) or not allowed:
        raise ValueError("frequencies must be positive and harmonics given")
    n_cont = f_hz / f0_ref_hz
    n = min(allowed, key=lambda a: abs(math.log(n_cont / a)))
    f0 = f_hz / n
    dev = f0 / f0_ref_hz - 1.0
    n_int = max(1, round(n_cont))
    return HarmonicEstimate(
        n, f0, dev, abs(dev) <= tolerance, n_cont, n_int, f_hz / n_int, f0_ref_hz, tolerance
    )
