"""Frequency scan on a time-offset axis (FreqScan view): grating bands, lasing, photodiode.

One frequency scan of a pulsed FBG laser (booster amplifier, fiber line, FBG gratings) shown
over the time offset per round trip. Only for looking at the data; nothing is rated.

* **Valid sweeps**: sweeps whose maximum level is ≤ −110 dBm (placeholder −120 dBm) are empty.
* **Grating bands**: for every nominal band G (typed in, or found automatically) with at
  least 3 points in G ± 0.6 nm: peak wavelength (argmax) and peak level per sweep in that
  window, at full OSA resolution.
* **Lasing threshold per band**: ref = 20th percentile of the band peak over the valid sweeps
  (ASE reflection of the grating without lasing); a sweep lases if its peak ≥ ref + 10 dB.
* **Reference frequency f_ref**: frequency of the strongest lasing sweep of the reference band
  (default: the strongest band).
* **Harmonic**: N = round(f_ref / b); b from the fiber length or from typed-in base frequencies
  (the base with the smaller remainder |f_ref/b − N| is used); f0 = f_ref / N.
* **Time offset**: Δt = (f − f_ref) / (f_ref · f0); positive Δt = higher frequency = shorter
  round trip. Optional path length ΔL = Δt · c / (2 · n_g) with n_g = 1.468 (1 ns ≈ 0.102 m).
* **Photodiode**: CH3 (and CH2 as driver pulse) averaged onto a 1-ns grid; the window runs
  from about 100 ns before to 150 ns after the pulse region (median pulse above 10 % of its
  amplitude). Median pulse = median over all sweeps per time bin; deviation = signal − median.
* **Lasing window map**: contiguous lasing ranges per grating on the Δt axis, each relative to
  the main window (strongest sweep) of the same grating; gaps up to max(3 frequency steps,
  1.5 ns) are bridged and windows of a single sweep dropped.

No recursion and no Python-level reductions over whole arrays: everything is NumPy.
"""

from __future__ import annotations

import json
import re
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

import numpy as np
import numpy.typing as npt

__all__ = [
    "BAND_COLORS",
    "EMPTY_LIMIT_DBM",
    "PRESETS",
    "BandTrace",
    "DtScan",
    "DtSettings",
    "LasingWindow",
    "MarkerRow",
    "PulseMap",
    "analyze_dt_scan",
    "band_centres",
    "choose_harmonic",
    "color_limits",
    "detect_bands",
    "distance_between",
    "free_markers",
    "guide_lines_ns",
    "lasing_windows",
    "marker_lines",
    "marker_rows",
    "neighbour_steps",
    "parse_markers",
    "path_length_m",
    "place_marker",
    "pulse_map",
    "read_frequency_table",
    "remove_marker",
    "rename_marker",
    "settings_from_dict",
    "time_offset_ns",
]

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]

BAND_COLORS = {  # wavelengths on a 5-nm grid in the C band
    1530.0: "#7b3fb5",  # violet
    1535.0: "#4b3fc4",  # indigo
    1540.0: "#1f5fd6",  # blue
    1545.0: "#17becf",  # turquoise
    1550.0: "#2ca02c",  # green
    1555.0: "#ff7f0e",  # orange
    1560.0: "#d62728",  # red
    1565.0: "#8c1d1d",  # dark red
}
BAND_HALF_NM = 0.6
BAND_MIN_POINTS = 3
EMPTY_LIMIT_DBM = -110.0
LASING_PERCENTILE = 20.0
LASING_MARGIN_DB = 10.0
GROUP_INDEX = 1.468
C0 = 299_792_458.0


@dataclass
class DtSettings:
    """Setup-specific parameters of the FreqScan view.

    Attributes:
        bands_nm: Nominal band centres; empty = find the gratings automatically.
        band_half_nm: Half width of a band window.
        min_points: Points needed inside a band.
        lasing_percentile: Percentile of the band peak used as ASE reference.
        lasing_margin_db: Lasing if the peak is this much above the reference.
        harmonic_from: ``bases`` (base frequencies of the lines), ``length`` (fiber length of
            the measurement: f0 = c / (k · n_g · L)) or ``manual``.
        bases_hz: Line name → base frequency b [Hz] (``harmonic_from = bases``).
        harmonic: N for ``manual``.
        fiber_length_m: Fiber length for ``length`` (``None`` = from the measurement).
        path_factor: k (2 = linear resonator, round trip).
        group_index: n_g for ΔL and the markers.
        markers: Points of interest as text, ``name = value unit`` separated by ``;``
            (unit ``ns`` = Δt, ``m`` = ΔL; ``±`` draws both signs); empty = none.
    """

    bands_nm: tuple[float, ...] = ()
    band_half_nm: float = BAND_HALF_NM
    min_points: int = BAND_MIN_POINTS
    lasing_percentile: float = LASING_PERCENTILE
    lasing_margin_db: float = LASING_MARGIN_DB
    harmonic_from: str = "length"
    bases_hz: dict[str, float] = field(default_factory=dict)
    harmonic: int = 1
    fiber_length_m: float | None = None
    path_factor: float = 2.0
    group_index: float = GROUP_INDEX
    markers: str = ""


PRESETS: dict[str, DtSettings] = {"generic": DtSettings()}
"""``generic``: gratings found automatically, harmonic from the fiber length."""


def save_preset(path: Path, settings: DtSettings) -> None:
    """Write setup parameters as JSON (the user's own setup, outside the repository)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(asdict(settings), indent=2, ensure_ascii=False)
    path.write_text(text + "\n", encoding="utf-8")


def load_preset(path: Path) -> DtSettings:
    """Read setup parameters written by :func:`save_preset`; missing entries = default.

    Raises:
        ValueError: The file is not a valid preset.
        OSError: The file cannot be read.
    """
    try:
        return settings_from_dict(json.loads(path.read_text(encoding="utf-8")))
    except ValueError as exc:
        raise ValueError(f"{path.name}: {exc}") from exc


def settings_from_dict(data: object) -> DtSettings:
    """Setup parameters from the dictionary form (``dataclasses.asdict``).

    Raises:
        ValueError: An entry is unknown or has a wrong type.
    """
    if not isinstance(data, dict):
        raise ValueError("not a preset")
    try:
        cfg = DtSettings(**data)
        cfg.bands_nm = tuple(float(v) for v in cfg.bands_nm)
        cfg.bases_hz = {str(k): float(v) for k, v in cfg.bases_hz.items()}
        parse_markers(cfg.markers)
    except (TypeError, AttributeError) as exc:
        raise ValueError(str(exc)) from exc
    if cfg.harmonic_from not in ("bases", "length", "manual"):
        raise ValueError(f"unknown harmonic_from {cfg.harmonic_from!r}")
    return cfg


_MARKER_FORMULA = re.compile(r"(?P<factor>[\d.,/\s]+)[*×·](?P<base>.+)$")


def _factor(text: str, entry: str) -> float:
    """``0.5`` or ``1/2``."""
    top, _, bottom = text.replace(",", ".").partition("/")
    try:
        return float(top) / float(bottom or 1)
    except (ValueError, ZeroDivisionError):
        raise ValueError(f"Marker '{entry}': expected 'name = 1/2 * other marker'") from None


def free_markers(text: str) -> list[tuple[int, str]]:
    """Markers with an own value (no formula): (number of the entry, name)."""
    entries = [e.strip() for e in text.replace("\n", ";").split(";") if e.strip()]
    out = []
    for i, entry in enumerate(entries):
        name, _, val = entry.rpartition("=")
        if not _MARKER_FORMULA.match(val.strip()):
            out.append((i, name.strip() or val.strip()))
    return out


def place_marker(settings: DtSettings, dt_ns: float, entry: int | None = 0) -> str:
    """Marker text with one marker moved to ``dt_ns``.

    Markers given by a formula follow. A marker whose name contains the name of the moved one
    (*half reflector* and *reflector*) is turned into a formula, so that it follows as well.

    Args:
        settings: Setup parameters with the present markers.
        dt_ns: New position Δt.
        entry: Number of the marker; ``None`` adds a new one. Without any marker, a marker and
            one at half its distance are created.

    Raises:
        ValueError: If the present text cannot be read or the entry does not exist.
    """
    parsed = parse_markers(settings.markers)
    texts = [e.strip() for e in settings.markers.replace("\n", ";").split(";") if e.strip()]
    per_m = settings.path_factor * settings.group_index / C0 * 1e9
    if not parsed or entry is None:
        used = {name for name, *_ in parsed}
        name = next(
            n
            for n in ("marker", *(f"marker {i}" for i in range(2, len(used) + 3)))
            if n not in used
        )
        texts.append(f"{name} = ±{abs(dt_ns) / per_m:.4g} m")
        if not parsed:
            texts.append(f"half {name} = 1/2 * {name}")
        return "; ".join(texts)
    if not 0 <= entry < len(parsed):
        raise ValueError(f"there is no marker number {entry + 1}")
    name, old, unit, both = parsed[entry]
    value = dt_ns / per_m if unit == "m" else dt_ns
    sign = "±" if both else ""
    number = f"{abs(value) if both else value:.4g}"
    texts[entry] = (f"{name} = " if name else "") + f"{sign}{number} {unit}"
    for i in range(entry + 1, len(parsed)):
        other, own, own_unit, own_both = parsed[i]
        follows = name and name in other and other != name and (own_unit, own_both) == (unit, both)
        if (
            follows
            and old
            and own / old > 0
            and not _MARKER_FORMULA.match(texts[i].rpartition("=")[2].strip())
        ):
            texts[i] = f"{other} = {own / old:.6g} * {name}"
    return "; ".join(texts)


def distance_between(
    f_a_hz: float, f_b_hz: float, f_ref_hz: float, f0_hz: float, settings: DtSettings
) -> tuple[float, float]:
    """Distance of two frequencies of a scan: Δt [ns] and ΔL [m], both with the sign of f_b − f_a.

    Δt = (f_b − f_a) / (f_ref · f0), ΔL = Δt · c / (k · n_g), like the markers.
    """
    dt = (f_b_hz - f_a_hz) / (f_ref_hz * f0_hz) * 1e9
    return dt, dt * 1e-9 * C0 / (settings.path_factor * settings.group_index)


@dataclass(frozen=True)
class MarkerRow:
    """One marker of the setup parameters, for a list."""

    name: str
    dt_ns: float
    dl_m: float
    both: bool
    depends: bool
    ns_per_m: float


def marker_rows(settings: DtSettings) -> list[MarkerRow]:
    """All markers with their position as time offset and path length (none if unreadable)."""
    try:
        parsed = parse_markers(settings.markers)
    except ValueError:
        return []
    free = {i for i, _name in free_markers(settings.markers)}
    per_m = settings.path_factor * settings.group_index / C0 * 1e9
    rows = []
    for i, (name, value, unit, both) in enumerate(parsed):
        ns = value * per_m if unit == "m" else value
        label = name or f"{value:g} {unit}"
        rows.append(MarkerRow(label, ns, ns / per_m, both, i not in free, per_m))
    return rows


def _entries(text: str) -> list[str]:
    return [e.strip() for e in text.replace("\n", ";").split(";") if e.strip()]


def _own_value(name: str, value: float, unit: str, both: bool) -> str:
    return (f"{name} = " if name else "") + f"{'±' if both else ''}{value:.4g} {unit}"


def remove_marker(text: str, entry: int) -> str:
    """Marker text without one marker; markers that depend on it keep their position.

    Raises:
        ValueError: If the text cannot be read or the entry does not exist.
    """
    parsed, texts = parse_markers(text), _entries(text)
    if not 0 <= entry < len(parsed):
        raise ValueError(f"there is no marker number {entry + 1}")
    for i, own in enumerate(texts):
        formula = _MARKER_FORMULA.match(own.rpartition("=")[2].strip())
        if formula and formula["base"].strip() == parsed[entry][0]:
            texts[i] = _own_value(*parsed[i])
    del texts[entry]
    return "; ".join(texts)


def rename_marker(text: str, entry: int, name: str) -> str:
    """Marker text with a new name for one marker, also in the markers that depend on it.

    Raises:
        ValueError: If the text cannot be read, the entry does not exist, or the name is empty,
            already used or contains one of ``; = *``.
    """
    parsed, texts, name = parse_markers(text), _entries(text), name.strip()
    if not 0 <= entry < len(parsed):
        raise ValueError(f"there is no marker number {entry + 1}")
    if not name or set(name) & set(";=*\n"):
        raise ValueError("A marker needs a name without ; = *")
    if any(m[0] == name for i, m in enumerate(parsed) if i != entry):
        raise ValueError(f"There is already a marker '{name}'")
    old = parsed[entry][0]
    texts[entry] = f"{name} = {texts[entry].rpartition('=')[2].strip()}"
    for i, own in enumerate(texts):
        head, _, value = own.rpartition("=")
        formula = _MARKER_FORMULA.match(value.strip())
        if old and formula and formula["base"].strip() == old:
            texts[i] = f"{head.strip()} = {formula['factor'].strip()} * {name}"
    return "; ".join(texts)


def parse_markers(text: str) -> list[tuple[str, float, str, bool]]:
    """Parse ``name = value unit; ...`` into (name, value, unit, both signs).

    ``unit`` is ``ns`` (Δt, default) or ``m`` (ΔL); a leading ``±`` marks both signs. The
    name is optional (``±3 m``). ``half = 1/2 * reflector`` depends on a marker named before
    it. Raises ValueError for an entry that cannot be read.
    """
    out: list[tuple[str, float, str, bool]] = []
    for raw in text.replace("\n", ";").split(";"):
        entry = raw.strip()
        if not entry:
            continue
        name, _, val = entry.rpartition("=")
        formula = _MARKER_FORMULA.match(val.strip())
        if formula:
            base = next((m for m in out if m[0] == formula["base"].strip()), None)
            if base is None:
                raise ValueError(f"Marker '{entry}': no marker '{formula['base']}' before it")
            out.append((name.strip(), _factor(formula["factor"], entry) * base[1], *base[2:]))
            continue
        val = val.strip().replace(",", ".")
        both = val.startswith(("±", "+-"))
        val = val.lstrip("±+-") if both else val
        unit = "ns"
        for u in ("ns", "m"):
            if val.endswith(u):
                unit, val = u, val[: -len(u)]
                break
        try:
            number = float(val.strip())
        except ValueError:
            raise ValueError(f"Marker '{entry}': expected 'name = value ns' or '... m'") from None
        out.append((name.strip(), number, unit, both))
    return out


def marker_lines(settings: DtSettings) -> list[tuple[str, float]]:
    """Points of interest as (label, Δt [ns]); ΔL is converted with Δt = k · ΔL · n_g / c.

    Entries that cannot be read are skipped (the setup box shows the error).
    """
    try:
        entries = parse_markers(settings.markers)
    except ValueError:
        return []
    lines: list[tuple[str, float]] = []
    for name, value, unit, both in entries:
        ns = value
        if unit == "m":
            ns = value * settings.path_factor * settings.group_index / C0 * 1e9
        label = name or f"{value:g} {unit}"
        lines.append((label, ns))
        if both and ns != 0:
            lines.append((label, -ns))
    return lines


def guide_lines_ns(settings: DtSettings) -> tuple[float, ...]:
    """Δt = 0 and the positions of all markers [ns]."""
    return (0.0, *(ns for _, ns in marker_lines(settings)))


# --------------------------------------------------------------------------- helpers
def time_offset_ns(f_hz: npt.ArrayLike, f_ref_hz: float, f0_hz: float) -> FloatArray:
    """Δt = (f − f_ref) / (f_ref · f0) in ns."""
    f = np.asarray(f_hz, dtype=float)
    return np.asarray((f - f_ref_hz) / (f_ref_hz * f0_hz) * 1e9, dtype=float)


def path_length_m(dt_ns: npt.ArrayLike, group_index: float = GROUP_INDEX) -> FloatArray:
    """ΔL = Δt · c / (2 · n_g) (1 ns ≈ 0.102 m)."""
    return np.asarray(np.asarray(dt_ns, dtype=float) * 1e-9 * C0 / (2.0 * group_index))


def choose_harmonic(f_ref_hz: float, bases: dict[str, float]) -> tuple[int, float, str]:
    """Harmonic N, fundamental f0 and the line name for the base with the smaller remainder."""
    best: tuple[float, int, float, str] | None = None
    for name, b in bases.items():
        n = max(1, round(f_ref_hz / b))
        rest = abs(f_ref_hz / b - n)
        if best is None or rest < best[0]:
            best = (rest, n, f_ref_hz / n, name)
    if best is None:
        raise ValueError("no base frequency given")
    return best[1], best[2], best[3]


def color_limits(values: npt.ArrayLike, low_percentile: float) -> tuple[float, float]:
    """Colour scale from a low percentile to the **maximum** (finite values only)."""
    v = np.asarray(values, dtype=float)
    v = v[np.isfinite(v)]
    if v.size == 0:
        return 0.0, 1.0
    lo, hi = float(np.percentile(v, low_percentile)), float(np.max(v))
    if hi <= lo:
        hi = lo + 1.0
    return lo, hi


def read_frequency_table(text: str) -> list[float | None]:
    """Frequencies in sweep order from a text table (first number per line; comma allowed).

    Lines without a number (headers, empty lines) are skipped.
    """
    out: list[float | None] = []
    for line in text.splitlines():
        for part in line.replace(";", "\t").replace(",", ".").split():
            try:
                out.append(float(part))
                break
            except ValueError:
                continue
    return out


# --------------------------------------------------------------------------- data classes
@dataclass
class BandTrace:
    """Peak of one grating band in every sweep (NaN for empty sweeps)."""

    nominal_nm: float
    peak_nm: FloatArray
    peak_dbm: FloatArray
    ref_dbm: float
    lasing: BoolArray
    margin_db: float = LASING_MARGIN_DB

    @property
    def threshold_dbm(self) -> float:
        """Lasing threshold ref + margin (default 10 dB)."""
        return self.ref_dbm + self.margin_db

    @property
    def strongest(self) -> int | None:
        """Sweep with the highest peak (lasing sweeps first), ``None`` if all are empty."""
        p = np.where(self.lasing, self.peak_dbm, np.nan)
        if not np.isfinite(p).any():
            p = self.peak_dbm
        if not np.isfinite(p).any():
            return None
        return int(np.nanargmax(p))

    @property
    def max_dbm(self) -> float:
        """Highest peak level of the band."""
        return float(np.nanmax(self.peak_dbm)) if np.isfinite(self.peak_dbm).any() else -np.inf


@dataclass
class DtScan:
    """Result of :func:`analyze_dt_scan` (arrays in sweep order).

    Attributes:
        f_hz: Frequency per sweep (NaN if unknown).
        valid: Sweep is not empty.
        bands: Grating bands found in the measuring range.
        ref_band: Nominal wavelength of the reference band (``None`` without bands).
        f_ref_hz: Reference frequency (``None`` if the x axis is the sweep number).
        harmonic: N.
        f0_hz: Fundamental frequency f0 = f_ref / N.
        line: Name of the base used.
        x: x value per sweep: Δt [ns], or the sweep number (1 …).
        x_is_dt: True if ``x`` is the time offset.
        strongest: Sweep with the highest peak in the whole scan.
        warnings: Notes about the data.
    """

    f_hz: FloatArray
    valid: BoolArray
    bands: list[BandTrace]
    ref_band: float | None
    f_ref_hz: float | None
    harmonic: int | None
    f0_hz: float | None
    line: str
    x: FloatArray
    x_is_dt: bool
    strongest: int | None
    warnings: list[str] = field(default_factory=list)

    @property
    def n(self) -> int:
        """Number of sweeps."""
        return int(self.valid.size)

    def band(self, nominal_nm: float) -> BandTrace | None:
        """Band by nominal wavelength."""
        return next((b for b in self.bands if abs(b.nominal_nm - nominal_nm) < 1e-6), None)

    def nearest(self, x: float) -> int | None:
        """Sweep nearest to an x value (valid sweeps only)."""
        idx = np.flatnonzero(self.valid & np.isfinite(self.x))
        if idx.size == 0:
            return None
        return int(idx[np.argmin(np.abs(self.x[idx] - x))])


def _valid_sweeps(spectra: FloatArray) -> BoolArray:
    p = spectra[:, :, 1]
    with np.errstate(invalid="ignore"):
        mx = np.max(np.where(np.isfinite(p), p, -np.inf), axis=1)
    return np.asarray(mx > EMPTY_LIMIT_DBM)


def _on_axis(grid: FloatArray, x: FloatArray, y: FloatArray) -> FloatArray:
    """``y`` on ``grid`` (linear interpolation, NaN outside the measured span)."""
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 2:
        return np.full(grid.shape, np.nan)
    order = np.argsort(x[ok])
    out = np.interp(grid, x[ok][order], y[ok][order], left=np.nan, right=np.nan)
    return np.asarray(out, dtype=float)


def detect_bands(
    spectra: FloatArray, valid: BoolArray, half_nm: float, max_bands: int = 8
) -> tuple[float, ...]:
    """Grating wavelengths found automatically (sorted).

    Peaks of the max-hold spectrum ≥ 10 dB above its median, at least 2·half apart, strongest
    first, at most ``max_bands``.
    """
    rows = np.flatnonzero(valid)
    if rows.size == 0:
        return ()
    x = spectra[rows[0], :, 0]
    with np.errstate(invalid="ignore"):
        p = np.where(spectra[rows, :, 1] > EMPTY_LIMIT_DBM, spectra[rows, :, 1], np.nan)
    axes = spectra[rows, :, 0]
    if not np.allclose(axes, x, atol=1e-6, equal_nan=True) and np.isfinite(axes).any():
        # sweeps with different spans: interpolated on one common axis
        grid = np.linspace(np.nanmin(axes), np.nanmax(axes), 4 * x.size)
        p = np.stack([_on_axis(grid, a, y) for a, y in zip(axes, p, strict=True)])
        x = grid
    hold = np.nanmax(np.where(np.isfinite(p), p, -np.inf), axis=0)
    ok = np.isfinite(hold) & np.isfinite(x)
    if ok.sum() < 3:
        return ()
    floor = float(np.median(hold[ok]))
    order = np.argsort(np.where(ok, hold, -np.inf))[::-1]
    found: list[float] = []
    for i in order:
        if not ok[i] or hold[i] < floor + 10.0 or len(found) >= max_bands:
            break
        if all(abs(x[i] - f) > 2 * half_nm for f in found):
            found.append(float(np.round(x[i], 2)))
    return tuple(sorted(found))


def _band(
    spectra: FloatArray, valid: BoolArray, nominal: float, cfg: DtSettings
) -> BandTrace | None:
    x, p = spectra[:, :, 0], spectra[:, :, 1]
    inside = np.isfinite(x) & (np.abs(x - nominal) <= cfg.band_half_nm)
    counts = inside.sum(axis=1)
    if not (counts[valid] >= cfg.min_points).any():
        return None
    with np.errstate(invalid="ignore"):
        masked = np.where(inside & np.isfinite(p) & (p > EMPTY_LIMIT_DBM), p, -np.inf)
    arg = np.argmax(masked, axis=1)
    rows = np.arange(spectra.shape[0])
    peak_dbm = masked[rows, arg]
    peak_nm = x[rows, arg]
    ok = valid & (counts >= cfg.min_points) & np.isfinite(peak_dbm)
    peak_dbm = np.where(ok, peak_dbm, np.nan)
    peak_nm = np.where(ok, peak_nm, np.nan)
    ref = float(np.percentile(peak_dbm[ok], cfg.lasing_percentile)) if ok.any() else np.nan
    with np.errstate(invalid="ignore"):
        lasing = ok & (peak_dbm >= ref + cfg.lasing_margin_db)
    return BandTrace(nominal, peak_nm, peak_dbm, ref, np.asarray(lasing), cfg.lasing_margin_db)


def band_centres(
    spectra: npt.ArrayLike, band: BandTrace, half_nm: float = BAND_HALF_NM, drop_db: float = 3.0
) -> FloatArray:
    """Centre wavelength (CWL) of a band per sweep [nm]: middle of the line at −``drop_db``.

    The outermost points of the band above the level are used, so a line with several maxima
    counts as one. Each edge is found by a straight line (in mW) to the next point outside.
    NaN for sweeps that do not lase or whose line is cut off by the measured span.
    """
    sp = np.asarray(spectra, dtype=float)
    out = np.full(sp.shape[0], np.nan)
    for i in np.flatnonzero(band.lasing):
        x, y = sp[i, :, 0], sp[i, :, 1]
        ok = np.isfinite(x) & np.isfinite(y)
        x, y = x[ok], y[ok]
        p = np.where(y > EMPTY_LIMIT_DBM, 10 ** (y / 10), 0.0)
        level = 10 ** ((band.peak_dbm[i] - drop_db) / 10)
        above = np.flatnonzero((np.abs(x - band.nominal_nm) <= half_nm) & (p >= level))
        if above.size == 0 or above[0] == 0 or above[-1] == x.size - 1:
            continue
        a, b = above[0], above[-1]
        left = np.interp(level, [p[a - 1], p[a]], [x[a - 1], x[a]])
        right = np.interp(level, [p[b + 1], p[b]], [x[b + 1], x[b]])
        out[i] = (left + right) / 2
    return out


def neighbour_steps(x: npt.ArrayLike, values: npt.ArrayLike, use: BoolArray) -> FloatArray:
    """Absolute change of ``values`` between neighbouring sweeps on the x axis.

    Only pairs of direct neighbours that are both in ``use`` count.
    """
    xs, v = np.asarray(x, dtype=float), np.asarray(values, dtype=float)
    order = np.flatnonzero(np.isfinite(xs))
    order = order[np.argsort(xs[order], kind="stable")]
    y = np.where(use & np.isfinite(v), v, np.nan)[order]
    d = np.abs(np.diff(y))
    return np.asarray(d[np.isfinite(d)])


def analyze_dt_scan(
    spectra: npt.ArrayLike,
    frequencies_hz: Sequence[float | None],
    settings: DtSettings | None = None,
    ref_band: float | None = None,
    fiber_length_m: float | None = None,
) -> DtScan:
    """Grating bands, lasing threshold, reference frequency, harmonic and Δt axis.

    Args:
        spectra: Array (sweeps, points, ≥2): wavelength [nm], level [dBm].
        frequencies_hz: Frequency per sweep (``None``/NaN if unknown; may be shorter).
        settings: Setup parameters (default: the generic preset).
        ref_band: Band used for f_ref (``None`` = the strongest band).
        fiber_length_m: Fiber length of the measurement (for ``harmonic_from = length``).
    """
    cfg = settings or DtSettings()
    sp = np.asarray(spectra, dtype=float)
    n = sp.shape[0]
    f = np.full(n, np.nan)
    for i, v in enumerate(frequencies_hz[:n]):
        if v is not None and np.isfinite(v) and v > 0:
            f[i] = float(v)
    valid = _valid_sweeps(sp)
    warnings: list[str] = []
    if (~valid).any():
        warnings.append(f"{int((~valid).sum())} empty sweeps (≤ {EMPTY_LIMIT_DBM:g} dBm) ignored")
    nominal = cfg.bands_nm or detect_bands(sp, valid, cfg.band_half_nm)
    bands = [b for g in nominal if (b := _band(sp, valid, float(g), cfg)) is not None]
    with np.errstate(invalid="ignore"):
        levels = np.max(np.where(np.isfinite(sp[:, :, 1]), sp[:, :, 1], -np.inf), axis=1)
    levels = np.where(valid, levels, -np.inf)
    strongest = int(np.argmax(levels)) if valid.any() else None

    chosen: BandTrace | None = None
    if bands:
        if ref_band is not None:
            chosen = next((b for b in bands if abs(b.nominal_nm - ref_band) < 1e-6), None)
        if chosen is None:
            lasing_bands = [b for b in bands if b.lasing.any()] or bands
            chosen = max(lasing_bands, key=lambda b: b.max_dbm)
    k_ref = chosen.strongest if chosen is not None else strongest

    fv = f[valid & np.isfinite(f)]
    has_f = fv.size >= 2 and float(np.ptp(fv)) > 0
    f_ref = f0 = None
    harmonic = None
    line = ""
    if has_f and k_ref is not None and np.isfinite(f[k_ref]):
        f_ref = float(f[k_ref])
        length = cfg.fiber_length_m or fiber_length_m
        if cfg.harmonic_from == "manual":
            harmonic, f0, line = max(1, cfg.harmonic), f_ref / max(1, cfg.harmonic), "manual N"
        elif cfg.harmonic_from == "length" and length:
            base = C0 / (cfg.path_factor * cfg.group_index * length)
            harmonic, f0, line = choose_harmonic(f_ref, {f"L = {length:g} m": base})
        elif cfg.bases_hz:
            harmonic, f0, line = choose_harmonic(f_ref, cfg.bases_hz)
        else:
            harmonic, f0, line = 1, f_ref, "N = 1 (no fiber length or base)"
            warnings.append("no fiber length or base frequency: N = 1 assumed")
        x = time_offset_ns(f, f_ref, f0)
        x_is_dt = True
    else:
        x = np.arange(1, n + 1, dtype=float)
        x_is_dt = False
        if not has_f:
            warnings.append("no frequency per sweep (or constant): x axis = sweep number")
    if not bands:
        warnings.append("no grating band in the measuring range")
    return DtScan(
        f_hz=f,
        valid=valid,
        bands=bands,
        ref_band=chosen.nominal_nm if chosen is not None else None,
        f_ref_hz=f_ref,
        harmonic=harmonic,
        f0_hz=f0,
        line=line,
        x=x,
        x_is_dt=x_is_dt,
        strongest=strongest,
        warnings=warnings,
    )


# --------------------------------------------------------------------------- photodiode
@dataclass
class PulseMap:
    """Photodiode (CH3) and driver (CH2) of every sweep on a 1-ns grid inside the pulse window.

    Attributes:
        t_ns: Time of each bin [ns] (same origin as the scope trace).
        pd: CH3 per sweep and bin (sweeps × bins), NaN for missing sweeps.
        driver: CH2 per sweep and bin (NaN if not recorded).
        median: Median pulse of CH3 per bin.
        onset_ns: Start of the pulse region (median pulse above 10 % of its amplitude).
    """

    t_ns: FloatArray
    pd: FloatArray
    driver: FloatArray
    median: FloatArray
    onset_ns: float = 0.0

    @property
    def deviation(self) -> FloatArray:
        """Signal minus the median pulse."""
        return np.asarray(self.pd - self.median[None, :])


def _rebin(t: FloatArray, y: FloatArray, edges: FloatArray) -> FloatArray:
    """Mean of ``y`` per bin of ``edges`` (NaN for empty bins)."""
    ok = np.isfinite(t) & np.isfinite(y)
    idx = np.searchsorted(edges, t[ok], side="right") - 1
    nb = edges.size - 1
    inside = (idx >= 0) & (idx < nb)
    s = np.bincount(idx[inside], weights=y[ok][inside], minlength=nb)
    c = np.bincount(idx[inside], minlength=nb)
    with np.errstate(invalid="ignore", divide="ignore"):
        return np.where(c > 0, s / np.maximum(c, 1), np.nan)


def pulse_map(
    scope: npt.ArrayLike,
    valid: npt.ArrayLike | None = None,
    pd_channel: int = 3,
    driver_channel: int = 2,
    bin_ns: float = 1.0,
    before_ns: float = 100.0,
    after_ns: float = 150.0,
) -> PulseMap | None:
    """Photodiode and driver per sweep on a ``bin_ns`` grid around the pulse (``None``: no data)."""
    sc = np.asarray(scope, dtype=float)
    if sc.ndim != 3 or sc.shape[2] <= pd_channel:
        return None
    n = sc.shape[0]
    use = np.ones(n, dtype=bool) if valid is None else np.asarray(valid, dtype=bool)[:n]
    t_all = sc[:, :, 0] * 1e9
    if not np.isfinite(sc[:, :, pd_channel]).any():
        return None
    t_lo, t_hi = float(np.nanmin(t_all)), float(np.nanmax(t_all))
    edges = np.arange(np.floor(t_lo / bin_ns) * bin_ns, t_hi + bin_ns, bin_ns)
    if edges.size < 2:
        return None
    pd = np.full((n, edges.size - 1), np.nan)
    drv = np.full_like(pd, np.nan)
    has_drv = sc.shape[2] > driver_channel and np.isfinite(sc[:, :, driver_channel]).any()
    for i in range(n):
        if not use[i]:
            continue
        pd[i] = _rebin(t_all[i], sc[i, :, pd_channel], edges)
        if has_drv:
            drv[i] = _rebin(t_all[i], sc[i, :, driver_channel], edges)
    centres = edges[:-1] + bin_ns / 2.0
    rows = np.isfinite(pd).any(axis=1)
    if not rows.any():
        return None
    med = np.nanmedian(pd[rows], axis=0)
    finite = np.isfinite(med)
    if not finite.any():
        return None
    lo, hi = float(np.nanmin(med)), float(np.nanmax(med))
    above = np.flatnonzero(finite & (med > lo + 0.1 * (hi - lo)))
    if above.size and hi > lo:
        a = max(0, int(above[0] - round(before_ns / bin_ns)))
        b = min(centres.size, int(above[-1] + round(after_ns / bin_ns)) + 1)
        onset = float(centres[above[0]])
    else:
        a, b = 0, centres.size
        onset = float(centres[0])
    return PulseMap(centres[a:b], pd[:, a:b], drv[:, a:b], med[a:b], onset)


# --------------------------------------------------------------------------- window map
@dataclass
class LasingWindow:
    """A contiguous lasing range of one grating on the Δt axis (relative to its main window)."""

    band_nm: float
    start_ns: float
    stop_ns: float
    sweeps: int
    main: bool


def lasing_windows(
    scan: DtScan, gap_steps: float = 3.0, min_gap_ns: float = 1.5
) -> tuple[list[LasingWindow], tuple[float, float] | None]:
    """Lasing windows of every band and the scanned Δt range (relative to the reference band).

    Each band uses its own strongest lasing sweep as reference (Δt = 0 = main window).
    """
    if scan.f0_hz is None:
        return [], None
    f, f0 = scan.f_hz, scan.f0_hz
    out: list[LasingWindow] = []
    for b in scan.bands:
        k = b.strongest
        if k is None or not b.lasing.any() or not np.isfinite(f[k]):
            continue
        dt = time_offset_ns(f, float(f[k]), f0)
        idx = np.flatnonzero(b.lasing & np.isfinite(dt))
        if idx.size == 0:
            continue
        order = idx[np.argsort(dt[idx])]
        x = dt[order]
        all_dt = np.sort(dt[scan.valid & np.isfinite(dt)])
        step = float(np.median(np.diff(all_dt))) if all_dt.size > 1 else 0.0
        gap = max(gap_steps * abs(step), min_gap_ns)
        breaks = np.flatnonzero(np.diff(x) > gap)
        starts = np.concatenate(([0], breaks + 1))
        stops = np.concatenate((breaks, [x.size - 1]))
        for s, e in zip(starts, stops, strict=True):
            count = int(e - s + 1)
            if count < 2:
                continue
            lo, hi = float(x[s]), float(x[e])
            out.append(LasingWindow(b.nominal_nm, lo, hi, count, bool(lo <= 0.0 <= hi)))
    rng = None
    if scan.x_is_dt:
        xv = scan.x[scan.valid & np.isfinite(scan.x)]
        if xv.size:
            rng = (float(np.min(xv)), float(np.max(xv)))
    return out, rng
