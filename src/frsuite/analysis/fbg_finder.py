"""FBG finder: gratings in one or many spectra with wavelength, level, width and position.

Works on reflection spectra and lasing lines (``peaks``) and on transmission spectra
(``dips``). Every sweep is searched on its own, then the lines are followed from sweep to
sweep, so a grating that drifts (temperature, strain) stays one grating and one that is only
visible in a few sweeps of a frequency scan is found as well.

1. **Floor**: running median of the valid points over ``floor_window_nm``; where most points
   are at the OSA detection limit, the median of all valid points of the sweep.
2. **Lines**: local maxima of the height h = P − floor (dips: floor − P) in dB with
   h ≥ ``min_height_db``, a prominence of at least half of that, and ``min_separation_nm``
   between two lines. A line needs ``min_points`` neighbouring points above h/2 (single noise
   spikes have one or two) and must not be wider than ``max_width_nm`` (ASE humps) nor
   narrower than half the RBW.
3. **Values**: wavelength from the selected peak method within ± 1.5 widths, level at the
   strongest (dips: deepest) point, width = FWHM of the linear |P − floor|.
4. **Following**: a line belongs to the nearest known grating closer than
   ``min_separation_nm`` to its last wavelength, otherwise it is a new grating.
5. **Position** (:func:`locate_gratings`, only frequency scans of a resonator): resonance
   frequency f_res = power-weighted centre of the neighbouring sweeps within 3 dB of the
   maximum; L = c₀ / (k·n_g·f_res/n), corrected for dispersion. The offset ΔL is
   relative to the nearest grating. Its range is half the width of that window (at least one
   frequency step) plus the effect of an uncertainty of the dispersion parameter of
   ``DISPERSION_UNCERTAINTY_PS_NM_KM`` over the wavelength distance to the nearest grating.
   Gratings closer together than their ranges get a note: their distance is not resolved.
   Gratings lasing in turn (gain competition) can cut each other's window; that shifts f_res
   and is not part of the range.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

import numpy as np
import numpy.typing as npt
from scipy.signal import find_peaks

from frsuite.analysis.peak import DEFAULT_DETECTION_LIMIT_DBM, find_peak, valid_mask
from frsuite.analysis.resonator import C0, ResonatorSettings, dispersion_delay_s
from frsuite.analysis.spectrum import width_from_data

__all__ = [
    "DISPERSION_UNCERTAINTY_PS_NM_KM",
    "FbgLine",
    "FinderSettings",
    "Grating",
    "find_gratings",
    "find_lines",
    "line_floor_dbm",
    "locate_gratings",
]

FloatArray = npt.NDArray[np.float64]

DISPERSION_UNCERTAINTY_PS_NM_KM = 1.0
"""Assumed uncertainty of the dispersion parameter D (standard fiber: about 16 to 18)."""


@dataclass
class FinderSettings:
    """Parameters of the FBG finder.

    Attributes:
        kind: ``"peaks"`` (reflection, lasing) or ``"dips"`` (transmission).
        min_height_db: Height above (depth below) the floor.
        min_separation_nm: Smallest distance of two gratings; also the largest step of one
            grating from sweep to sweep.
        max_width_nm: Wider lines are ASE, not a grating.
        min_points: Neighbouring points above half the height (in dB).
        floor_window_nm: Width of the running median.
        peak_method: Method for the wavelength (see :mod:`.peak`).
        detection_limit_dbm: OSA detection limit.
    """

    kind: str = "peaks"
    min_height_db: float = 10.0
    min_separation_nm: float = 0.5
    max_width_nm: float = 2.0
    min_points: int = 3
    floor_window_nm: float = 3.0
    peak_method: str = "gaussian"
    detection_limit_dbm: float | None = DEFAULT_DETECTION_LIMIT_DBM


@dataclass
class FbgLine:
    """One grating line in one sweep."""

    sweep: int
    wavelength_nm: float
    level_dbm: float
    height_db: float
    width_nm: float | None
    uncertainty_nm: float | None = None


@dataclass
class Grating:
    """A grating found in one or more sweeps; the values are those of its strongest sweep.

    Attributes:
        lines: The line of every sweep in which the grating was found.
        f_res_hz: Generator frequency at resonance (frequency scans only).
        length_m: Resonator length L up to this grating, dispersion-corrected.
        offset_m: ΔL to the nearest grating.
        length_range_m: ± range of ΔL (resonance window and dispersion, see step 5).
        note: Limitation of the position.
    """

    lines: list[FbgLine] = field(default_factory=list)
    f_res_hz: float | None = None
    length_m: float | None = None
    offset_m: float | None = None
    length_range_m: float | None = None
    note: str = ""

    @property
    def best(self) -> FbgLine:
        """Line of the strongest sweep."""
        return max(self.lines, key=lambda ln: ln.height_db)

    @property
    def span_nm(self) -> tuple[float, float]:
        """Smallest and largest wavelength over the sweeps."""
        w = [ln.wavelength_nm for ln in self.lines]
        return min(w), max(w)

    def wavelengths(self, n_sweeps: int) -> FloatArray:
        """Wavelength per sweep, NaN where the grating was not found."""
        out = np.full(n_sweeps, np.nan)
        for ln in self.lines:
            out[ln.sweep] = ln.wavelength_nm
        return out


def line_floor_dbm(
    x: FloatArray, p: FloatArray, valid: npt.NDArray[np.bool_], window_nm: float
) -> FloatArray:
    """Floor of a spectrum (step 1 of the module docstring)."""
    overall = float(np.median(p[valid]))
    lo, hi = float(x.min()), float(x.max())
    n = min(200, int(np.ceil((hi - lo) / (window_nm / 4))) + 1)
    if n < 6:  # the window is about as wide as the span
        return np.full_like(p, overall)
    knots = np.linspace(lo, hi, n)
    values = np.full(n, overall)
    for k, c in enumerate(knots):
        near = np.abs(x - c) <= window_nm / 2
        good = near & valid
        if near.sum() >= 5 and good.sum() > 0.5 * near.sum():
            values[k] = float(np.median(p[good]))
    return np.asarray(np.interp(x, knots, values), dtype=float)


def find_lines(
    wl_nm: npt.ArrayLike,
    power_dbm: npt.ArrayLike,
    settings: FinderSettings | None = None,
    rbw_nm: float | None = None,
    sweep: int = 0,
) -> list[FbgLine]:
    """Grating lines of one spectrum, sorted by wavelength (empty if there are none)."""
    st = settings or FinderSettings()
    if st.kind not in ("peaks", "dips"):
        raise ValueError(f"unknown kind '{st.kind}' (peaks or dips)")
    x = np.asarray(wl_nm, dtype=float)
    p = np.asarray(power_dbm, dtype=float)
    ok = np.isfinite(x) & np.isfinite(p)
    x, p = x[ok], p[ok]
    if x.size < 5:
        return []
    order = np.argsort(x)
    x, p = x[order], p[order]
    valid = valid_mask(p, st.detection_limit_dbm)
    if valid.sum() < 3:
        return []
    floor = line_floor_dbm(x, p, valid, st.floor_window_nm)
    dips = st.kind == "dips"
    # a dip down to the detection limit is a valid (deep) dip
    height = floor - p if dips else np.where(valid, p - floor, -st.min_height_db)
    step = float(np.median(np.diff(x)))
    if step <= 0:
        return []
    idx, _ = find_peaks(
        height,
        height=st.min_height_db,
        prominence=st.min_height_db / 2,
        distance=max(1, round(st.min_separation_nm / step)),
    )
    # |P - floor| in mW: the line without its floor
    y = np.clip((10 ** (floor / 10) - 10 ** (p / 10)) * (1 if dips else -1), 0.0, None)
    out: list[FbgLine] = []
    for i in map(int, idx):
        above = height >= height[i] / 2
        a = b = i
        while a > 0 and above[a - 1]:
            a -= 1
        while b < x.size - 1 and above[b + 1]:
            b += 1
        if b - a + 1 < st.min_points or a == 0 or b == x.size - 1:
            continue
        width: float | None
        try:
            left, right = width_from_data(x, y, i, y[i] / 2)
            width = right - left
        except ValueError:
            width = None
        if width is not None and (
            width > st.max_width_nm or (rbw_nm is not None and width < 0.5 * rbw_nm)
        ):
            continue
        wl, err = _centre(x, y, i, a, b, width, st.peak_method)
        out.append(FbgLine(sweep, wl, float(p[i]), float(height[i]), width, err))
    return out


def _centre(
    x: FloatArray, y: FloatArray, i: int, a: int, b: int, width: float | None, method: str
) -> tuple[float, float | None]:
    """Wavelength of a line from the selected peak method (raw point if it fails)."""
    half = 1.5 * width if width else (x[b] - x[a]) / 2
    w = np.abs(x - x[i]) <= max(half, 3 * (x[i] - x[i - 1]))
    level = 10 * np.log10(np.clip(y[w], y[i] * 1e-6, None))
    try:
        r = find_peak(x[w], level, method, None)
    except ValueError:
        return float(x[i]), None
    if r.fallback or abs(r.wavelength_nm - x[i]) > max(half, 0.0):
        return float(x[i]), None
    return float(r.wavelength_nm), r.uncertainty_nm


def find_gratings(
    spectra: Sequence[tuple[npt.ArrayLike, npt.ArrayLike] | None],
    settings: FinderSettings | None = None,
    rbw_nm: Sequence[float | None] | None = None,
) -> list[Grating]:
    """Gratings of a series of sweeps, sorted by wavelength.

    Args:
        spectra: (wavelength [nm], level [dBm]) per sweep in measuring order; ``None`` for
            a sweep without spectrum.
        settings: Finder parameters.
        rbw_nm: OSA resolution per sweep.
    """
    st = settings or FinderSettings()
    tracks: list[Grating] = []
    for k, sp in enumerate(spectra):
        if sp is None:
            continue
        lines = find_lines(sp[0], sp[1], st, rbw_nm[k] if rbw_nm is not None else None, k)
        pairs = sorted(
            (abs(ln.wavelength_nm - t.lines[-1].wavelength_nm), a, b)
            for a, ln in enumerate(lines)
            for b, t in enumerate(tracks)
        )
        used_lines: set[int] = set()
        used_tracks: set[int] = set()
        for dist, a, b in pairs:
            if dist > st.min_separation_nm:
                break
            if a in used_lines or b in used_tracks:
                continue
            tracks[b].lines.append(lines[a])
            used_lines.add(a)
            used_tracks.add(b)
        tracks += [Grating([ln]) for a, ln in enumerate(lines) if a not in used_lines]
    return sorted(tracks, key=lambda g: g.best.wavelength_nm)


def locate_gratings(
    gratings: Sequence[Grating],
    frequencies_hz: Sequence[float | None],
    resonator: ResonatorSettings,
    divider: float = 1.0,
) -> bool:
    """Add the position of every grating from a frequency scan (step 5 of the docstring).

    Only meaningful if the gratings are the mirrors of a resonator (pulsed fiber laser) and all
    of them are resonant at the same harmonic ``divider``.

    Returns:
        False (and nothing changed) if there are fewer than five different frequencies.
    """
    f = np.array([np.nan if v is None else float(v) for v in frequencies_hz])
    scanned = np.unique(f[np.isfinite(f) & (f > 0)])
    if scanned.size < 5:
        return False
    located: list[Grating] = []
    for g in gratings:
        level: dict[float, float] = {}  # repeated sweeps at one frequency: the strongest
        for ln in g.lines:
            fk = float(f[ln.sweep])
            if np.isfinite(fk) and fk > 0:
                level[fk] = max(level.get(fk, -np.inf), ln.level_dbm)
        if not level:
            continue
        # level at every scanned frequency; -inf where the grating was not found
        p = np.array([level.get(float(v), -np.inf) for v in scanned])
        top = int(np.argmax(p))
        near = p >= p[top] - 3.0
        a = b = top
        while a > 0 and near[a - 1]:
            a -= 1
        while b < p.size - 1 and near[b + 1]:
            b += 1
        w = 10 ** (p[a : b + 1] / 10)
        f_res = float(np.sum(scanned[a : b + 1] * w) / np.sum(w))
        factor = resonator.k * resonator.group_index
        tof = divider / f_res
        length = C0 * tof / factor
        delay = float(dispersion_delay_s(length, g.best.wavelength_nm, resonator))
        g.f_res_hz = f_res
        g.length_m = C0 * (tof - delay) / factor
        step = float(np.median(np.diff(scanned)))
        g.length_range_m = length * max(scanned[b] - scanned[a], step) / 2 / f_res
        g.note = (
            "resonance at the edge of the scan: position is only a limit"
            if a == 0 or b == p.size - 1
            else ""
        )
        located.append(g)
    _add_offsets(gratings, resonator)
    return bool(located)


def _add_offsets(gratings: Sequence[Grating], resonator: ResonatorSettings) -> None:
    """ΔL to the nearest grating, its range, and a note where the distance is not resolved."""
    pos = [
        (k, g, g.length_m, g.length_range_m)
        for k, g in enumerate(gratings, 1)
        if g.length_m is not None and g.length_range_m is not None
    ]
    if not pos:
        return
    _, nearest, l_min, _ = min(pos, key=lambda t: t[2])

    def dispersion_range(a: Grating, b: Grating) -> float:
        # the same delay error 1 ps/(nm·km) · k·L · Δλ as a length: k cancels
        d_nm = abs(a.best.wavelength_nm - b.best.wavelength_nm)
        delay = DISPERSION_UNCERTAINTY_PS_NM_KM * 1e-12 * d_nm * l_min / 1000.0
        return C0 * delay / resonator.group_index

    for k, g, length, window in pos:
        g.offset_m = length - l_min
        g.length_range_m = float(window + dispersion_range(g, nearest))
        close = [
            str(m)
            for m, other, l_other, w_other in pos
            if m != k
            and abs(length - l_other) < np.hypot(window, w_other) + dispersion_range(g, other)
        ]
        if close:
            text = f"distance to FBG {', '.join(close)} not resolved (smaller than the range)"
            g.note = "; ".join(filter(None, (g.note, text)))
