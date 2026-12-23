"""Opening measurement files of any supported format, with lazy loading of the arrays.

:func:`open_measurement` reads only the metadata and the array shapes (from the ``.npy``
headers inside the ``.npz``); the arrays are unpacked on first access. This keeps loading
of whole folders fast and the memory use low. Supported formats:

* ``v2``      - current format (``.npz`` + ``.json``, schema version 2)
* ``npz_v1``  - AIO Control files (``spectra``, ``scope``, ``peaks``, ``metadata`` as text)
* ``npy_v1``  - single spectra of the first version (one ``.npy`` per spectrum, optional ``.json``)
"""

from __future__ import annotations

import json
import logging
import pickle
import re
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from frsuite.core.model import (
    SCHEMA_NAMES,
    FloatArray,
    Measurement,
    MeasurementMeta,
    MeasurementMode,
    Quantity,
    Source,
    Status,
)
from frsuite.io.legacy import LoadNote, convert_legacy_metadata
from frsuite.io.legacy_arrays import (
    ALTERNATIVE_KEYS,
    guess_role,
    normalize_array,
    normalized_shape,
    read_object_member,
    stack_ragged,
)
from frsuite.io.naming import parse_measurement_name
from frsuite.io.notes import NotesEdit, apply_notes, load_notes

__all__ = [
    "LegacyFormatError",
    "MeasurementFile",
    "NotAMeasurementError",
    "legacy_mode",
    "open_measurement",
    "set_legacy_mode",
]

log = logging.getLogger(__name__)

ARRAY_KEYS = ("spectra", "scope", "peaks")
_OLD_NPY_NAME = re.compile(r"^(?:Spektrum_)?(\d{4})_(\d{6})$")


class NotAMeasurementError(ValueError):
    """The file is not a measurement (e.g. a ``.npy`` with a peak list)."""


class LegacyFormatError(ValueError):
    """An old file (AIO Control ``.npz``/``.npy``) while the legacy mode is off."""


_legacy_allowed = True


def set_legacy_mode(on: bool) -> None:
    """Allow (``True``) or refuse old file formats in :func:`open_measurement`.

    The program starts with old files refused (normal mode) unless it is started with
    ``--legacy``; as a library everything is allowed.
    """
    global _legacy_allowed
    _legacy_allowed = bool(on)


def legacy_mode() -> bool:
    """True if old file formats are read (with all corrections for their known defects)."""
    return _legacy_allowed


def _read_npy_header(fh: Any) -> tuple[int, ...]:
    version = np.lib.format.read_magic(fh)
    if version == (1, 0):
        shape, _, _ = np.lib.format.read_array_header_1_0(fh)
    else:
        shape, _, _ = np.lib.format.read_array_header_2_0(fh)
    return tuple(shape)


Header = tuple[tuple[int, ...], "np.dtype[Any]"]


def npz_headers(path: Path) -> dict[str, Header | None]:
    """Return shape and dtype of all arrays in an ``.npz`` without unpacking the data.

    A damaged member is returned as ``None``.

    Raises:
        ValueError: If the file is not a valid ZIP archive (e.g. saving was interrupted).
    """
    out: dict[str, Header | None] = {}
    try:
        zf = zipfile.ZipFile(path)
    except zipfile.BadZipFile as exc:
        raise ValueError(
            f"'{path.name}' is damaged or not an .npz file (no valid ZIP archive); "
            "saving may have been interrupted."
        ) from exc
    with zf:
        for info in zf.infolist():
            if not info.filename.endswith(".npy"):
                continue
            try:
                with zf.open(info) as fh:
                    version = np.lib.format.read_magic(fh)
                    if version == (1, 0):
                        shape, _, dtype = np.lib.format.read_array_header_1_0(fh)
                    else:
                        shape, _, dtype = np.lib.format.read_array_header_2_0(fh)
                out[info.filename[:-4]] = (tuple(shape), dtype)
            except Exception:  # damaged member: keep reading the others
                out[info.filename[:-4]] = None
    return out


def npz_shapes(path: Path) -> dict[str, tuple[int, ...]]:
    """Return the shapes of all readable arrays in an ``.npz`` without unpacking the data."""
    return {k: v[0] for k, v in npz_headers(path).items() if v is not None}


def _decode_metadata(raw: Any) -> dict[str, Any]:
    if isinstance(raw, np.ndarray):
        raw = raw.item() if raw.ndim == 0 else raw.tolist()
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    if isinstance(raw, dict):
        return raw
    data = json.loads(str(raw))
    if not isinstance(data, dict):
        raise ValueError("metadata is not a JSON object")
    return data


class MeasurementFile:
    """A measurement file on disk with metadata loaded and arrays loaded on demand.

    Attributes:
        path: Path of the ``.npz`` or ``.npy`` file.
        meta: Metadata (schema version 2; legacy files are converted when opened).
        format: ``"v2"``, ``"npz_v1"`` or ``"npy_v1"``.
        notes: Messages from loading, as (level, text) with level info/warn/error.
        shapes: Shapes of the arrays present in the file.
    """

    def __init__(
        self,
        path: Path,
        meta: MeasurementMeta,
        file_format: str,
        shapes: dict[str, tuple[int, ...]],
        notes: list[LoadNote],
        members: dict[str, str] | None = None,
        ragged: set[str] | None = None,
    ) -> None:
        """Create the object; use :func:`open_measurement` instead of calling this directly."""
        self.path = path
        self.meta = meta
        self.format = file_format
        self.shapes = shapes
        self.notes = notes
        self.members = members or {k: k for k in shapes}
        self.ragged = ragged or set()
        self._arrays: dict[str, FloatArray] | None = None
        self.notes_edit: NotesEdit | None = None
        """Notes edited after the measurement (``None`` if there are none)."""

    def __repr__(self) -> str:
        return (
            f"MeasurementFile({self.path.name!r}, format={self.format!r}, "
            f"mode={self.meta.mode.value!r}, sweeps={self.n_sweeps})"
        )

    # ------------------------------------------------------------------ properties
    @property
    def name(self) -> str:
        """File name without suffix."""
        return self.path.stem

    @property
    def n_sweeps(self) -> int:
        """Number of sweeps (from the array shapes)."""
        for key in ARRAY_KEYS:
            if key in self.shapes:
                return int(self.shapes[key][0])
        return len(self.meta.sweeps)

    def has(self, key: str) -> bool:
        """True if the file contains the array ``key``."""
        return key in self.shapes

    @property
    def is_loaded(self) -> bool:
        """True if the arrays are currently unpacked in memory."""
        return self._arrays is not None

    # ------------------------------------------------------------------ arrays
    def load(self) -> None:
        """Unpack all arrays into memory (called automatically on first access)."""
        if self._arrays is not None:
            return
        arrays: dict[str, FloatArray] = {}
        if self.format == "npy_v1":
            data = np.asarray(np.load(self.path, allow_pickle=False), dtype=float)
            spec = normalize_array("spectra", data).copy()
            # Third column was stored in different units in old files -> recompute in mW.
            spec[0, :, 2] = 10.0 ** (spec[0, :, 1] / 10.0)
            arrays["spectra"] = spec
        else:
            with np.load(self.path, allow_pickle=False) as z:
                for key in self.shapes:
                    member = self.members.get(key, key)
                    if key in self.ragged:
                        raw = stack_ragged(read_object_member(self.path, member))
                    else:
                        raw = z[member]
                    arrays[key] = normalize_array(key, raw)
        self._arrays = arrays
        if "scope" in arrays:
            self._update_recorded_channels(arrays["scope"])

    def unload(self) -> None:
        """Free the unpacked arrays (they are re-read on the next access)."""
        self._arrays = None

    def _get(self, key: str) -> FloatArray | None:
        if key not in self.shapes:
            return None
        self.load()
        assert self._arrays is not None
        return self._arrays.get(key)

    def sweep_spectrum(self, index: int) -> FloatArray | None:
        """Spectrum of one sweep (points, 3); padding rows of ragged files are removed."""
        spectra = self.spectra
        if spectra is None or index >= spectra.shape[0]:
            return None
        sp: FloatArray = spectra[index]
        n = self.meta.sweeps[index].n_points if index < len(self.meta.sweeps) else None
        if n is not None and 0 < n < sp.shape[0]:
            sp = sp[:n]
        if "spectra" in self.ragged:
            sp = np.asarray(sp[np.isfinite(sp[:, 0])], dtype=float)
        return sp

    def sweep_scope(self, index: int) -> FloatArray | None:
        """Scope trace of one sweep (samples, 5); padding rows of ragged files are removed."""
        scope = self.scope
        if scope is None or index >= scope.shape[0]:
            return None
        sc: FloatArray = scope[index]
        n = self.meta.sweeps[index].n_samples if index < len(self.meta.sweeps) else None
        if n is not None and 0 < n < sc.shape[0]:
            sc = sc[:n]
        if "scope" in self.ragged:
            sc = np.asarray(sc[np.isfinite(sc[:, 0])], dtype=float)
        return sc

    @property
    def spectra(self) -> FloatArray | None:
        """Array (sweeps, points, 3): wavelength [nm], power [dBm], power [mW]."""
        return self._get("spectra")

    @property
    def scope(self) -> FloatArray | None:
        """Array (sweeps, samples, 5): time [s], CH1-CH4 [V]."""
        return self._get("scope")

    @property
    def peaks(self) -> FloatArray | None:
        """Array (sweeps, 3): frequency [Hz], peak power [dBm], peak wavelength [nm]."""
        return self._get("peaks")

    def to_measurement(self) -> Measurement:
        """Return a complete in-memory :class:`~frsuite.core.model.Measurement`."""
        return Measurement(self.meta, self.spectra, self.scope, self.peaks)

    def _update_recorded_channels(self, scope: FloatArray) -> None:
        """Mark channels as recorded or not, based on whether they contain any data."""
        for ch in self.meta.channels:
            m = re.fullmatch(r"CH([1-4])", ch.channel.upper())
            if m is not None and scope.shape[-1] > int(m.group(1)):
                ch.recorded = bool(np.any(np.isfinite(scope[:, :, int(m.group(1))])))
        empty = [c.channel for c in self.meta.channels if not c.recorded]
        if empty and self.format != "v2":
            self.notes.append(("info", f"Channels not recorded (only NaN): {', '.join(empty)}."))


# --------------------------------------------------------------------------- opening
def open_measurement(path: str | Path) -> MeasurementFile:
    """Open a measurement file of any supported format.

    Only metadata and array shapes are read; arrays are loaded on first access.

    Args:
        path: Path of a ``.npz`` or ``.npy`` file.

    Returns:
        The opened file.

    Raises:
        NotAMeasurementError: For ``.npy`` files that are not spectra.
        ValueError: For unsupported file types or unreadable files.
    """
    path = Path(path).resolve()
    suffix = path.suffix.lower()
    if suffix == ".npy":
        mf = _open_npy(path)
    elif suffix == ".npz":
        mf = _open_npz(path)
    else:
        raise ValueError(f"Unsupported file type '{path.suffix}' (expected .npz or .npy).")
    if mf.format != "v2" and not _legacy_allowed:
        raise LegacyFormatError(
            f"old file format ({mf.format}); start Fiber Resonance Suite with "
            "--legacy to read old files"
        )
    _apply_notes_file(mf)
    return mf


def _apply_notes_file(mf: MeasurementFile) -> None:
    """Apply notes edited after the measurement (``<name>.notes.json``, decision D6)."""
    try:
        edit = load_notes(mf.path)
    except ValueError as exc:
        mf.notes.append(("warn", f"Edited notes ignored: {exc}."))
        return
    if edit is None:
        return
    mf.notes_edit = edit
    apply_notes(mf.meta, edit)
    mf.notes.append(("info", f"Notes edited later are shown (from {mf.path.stem}.notes.json)."))


def _read_sidecar(path: Path, notes: list[LoadNote]) -> dict[str, Any] | None:
    json_path = path.with_suffix(".json")
    if not json_path.exists():
        return None
    try:
        with open(json_path, encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as exc:
        notes.append(("error", f".json exists but cannot be read: {exc}"))
        return None
    if not isinstance(data, dict):
        notes.append(("error", ".json does not contain a JSON object."))
        return None
    return data


_EXPECTED_TEXT = {
    "spectra": "(sweeps, points, 3)",
    "scope": "(sweeps, samples, 5)",
    "peaks": "(sweeps, 3)",
}


def _collect_arrays(
    path: Path, headers: dict[str, Header | None], notes: list[LoadNote]
) -> tuple[dict[str, tuple[int, ...]], dict[str, str], set[str], set[str]]:
    """Find the usable arrays and their normalised shapes.

    Returns:
        shapes, members (role -> member name), ragged roles, member names used.
    """
    shapes: dict[str, tuple[int, ...]] = {}
    members: dict[str, str] = {}
    ragged: set[str] = set()
    used: set[str] = set()
    for key in ARRAY_KEYS:
        if key not in headers:
            continue
        used.add(key)
        header = headers[key]
        if header is None:
            notes.append(("error", f"'{key}' is damaged in the file and ignored."))
            continue
        shape, dtype = header
        if dtype.hasobject:
            if shape == ():
                notes.append(("info", f"'{key}' is stored empty (not recorded)."))
                continue
            try:
                shape = tuple(stack_ragged(read_object_member(path, key)).shape)
            except (pickle.UnpicklingError, ValueError, TypeError) as exc:
                notes.append(
                    ("error", f"'{key}' is stored as Python objects and unreadable: {exc}")
                )
                continue
            ragged.add(key)
            notes.append(("info", f"'{key}': sweeps of different length, padded with NaN."))
        norm = normalized_shape(key, shape)
        if norm is None:
            if shape == () or 0 in shape:
                notes.append(("info", f"'{key}' is empty (not recorded)."))
            else:
                notes.append(
                    (
                        "error",
                        f"'{key}' has shape {shape}; ignored (expected {_EXPECTED_TEXT[key]}).",
                    )
                )
            continue
        if norm != shape:
            notes.append(("info", f"'{key}' stored in an older shape {shape}, read as {norm}."))
        shapes[key] = norm
        members[key] = key
    for alt in ALTERNATIVE_KEYS:
        header = headers.get(alt)
        if header is None or alt in used:
            continue
        shape, dtype = header
        role = None if dtype.hasobject else guess_role(shape)
        if role is None or role in shapes:
            continue
        norm = normalized_shape(role, shape)
        if norm is None:
            continue
        shapes[role] = norm
        members[role] = alt
        used.add(alt)
        what = "scope trace" if role == "scope" else "spectrum"
        notes.append(
            ("info", f"Array '{alt}' {shape} read as {what} (older file without the usual names).")
        )
    return shapes, members, ragged, used


def _read_metadata(
    path: Path, headers: dict[str, Header | None], notes: list[LoadNote]
) -> dict[str, Any] | None:
    if "metadata" not in headers:
        return None
    try:
        with np.load(path, allow_pickle=False) as z:
            return _decode_metadata(z["metadata"])
    except (ValueError, TypeError) as first:
        # Older files sometimes stored the dictionary itself (pickled object array).
        try:
            return _decode_metadata(read_object_member(path, "metadata"))
        except (pickle.UnpicklingError, ValueError, TypeError, KeyError):
            notes.append(("warn", f"Metadata inside the .npz cannot be read: {first}"))
            return None


def _fill_frequency_from_peaks(mf: MeasurementFile) -> None:
    """Legacy frequency scans: take a missing generator frequency from the ``peaks`` array."""
    if "peaks" not in mf.shapes or "peaks" in mf.ragged:
        return
    missing = [
        s for s in mf.meta.sweeps if not (s.get("generator", "frequency") or Quantity(None)).ok
    ]
    if not missing:
        return
    try:
        with np.load(mf.path, allow_pickle=False) as z:
            freqs = normalize_array("peaks", z[mf.members.get("peaks", "peaks")])[:, 0]
    except (ValueError, KeyError, OSError):
        return
    filled = 0
    for s in missing:
        if s.index < len(freqs) and np.isfinite(freqs[s.index]):
            s.set(
                "generator",
                "frequency",
                Quantity(
                    float(freqs[s.index]),
                    "Hz",
                    Source.DERIVED,
                    Status.OK,
                    reason="not in the sweep metadata; taken from the legacy 'peaks' array",
                ),
            )
            filled += 1
    if filled:
        mf.notes[:] = [n for n in mf.notes if not n[1].startswith("Generator frequency missing")]
        rest = len(missing) - filled
        if rest:
            mf.notes.append(("error", f"Generator frequency missing in {rest} sweeps."))
        mf.notes.append(
            ("info", f"Generator frequency of {filled} sweeps taken from the 'peaks' array.")
        )


def _open_npz(path: Path) -> MeasurementFile:
    notes: list[LoadNote] = []
    headers = npz_headers(path)
    shapes, members, ragged, used = _collect_arrays(path, headers, notes)
    unknown = set(headers) - {*ARRAY_KEYS, "metadata"} - used
    if unknown:
        notes.append(("info", f"Further keys in the file (not used): {sorted(unknown)}."))
    if not shapes:
        notes.append(
            (
                "error",
                "The file contains no readable spectra or scope traces "
                f"(arrays in the file: {sorted(headers) or 'none'}).",
            )
        )

    raw = _read_metadata(path, headers, notes)
    source = "npz" if raw is not None else "none"
    if raw is None:
        raw = _read_sidecar(path, notes)
        if raw is not None:
            source = "json"
            notes.append(("info", "Metadata read from the .json next to the file."))
        else:
            notes.append(("error", "No metadata found (neither in the .npz nor as .json)."))

    n_sweeps = next((int(shapes[k][0]) for k in ARRAY_KEYS if k in shapes), 0)

    if raw is not None and raw.get("schema") in SCHEMA_NAMES:
        meta = MeasurementMeta.from_dict(raw)
        mf = MeasurementFile(path, meta, "v2", shapes, notes)
        if len(meta.sweeps) != n_sweeps:
            notes.append(
                (
                    "warn",
                    f"Metadata describe {len(meta.sweeps)} sweeps, the arrays contain {n_sweeps}.",
                )
            )
        return mf

    parsed = parse_measurement_name(path.stem)
    if parsed is not None:
        mode = parsed.mode
    elif "scope" in shapes and "spectra" not in shapes:
        mode = MeasurementMode.SCOPE_SNAPSHOT
    else:
        notes.append(("warn", f"File name does not follow NNNN_<Mode>_HHMMSS: {path.stem}"))
        mode = MeasurementMode.UNKNOWN
    counts = {k: shapes[k][0] for k in ("spectra", "scope") if k in shapes}
    if len(set(counts.values())) > 1:
        notes.append(("warn", f"Different numbers of sweeps in the arrays: {counts}."))
    meta, more = convert_legacy_metadata(
        raw,
        n_sweeps=n_sweeps,
        mode=mode,
        file_name=path.stem,
        file_format="npz_v1",
        metadata_source=source,
        has_scope="scope" in shapes,
    )
    notes.extend(more)
    if "scope" in shapes:
        notes.append(("info", "Scope time axis starts at 0; the trigger offset was not stored."))
        if "spectra" in shapes:
            notes.append(("info", "Spectrum and scope trace were recorded one after the other."))
    mf = MeasurementFile(path, meta, "npz_v1", shapes, notes, members, ragged)
    _fill_frequency_from_peaks(mf)
    return mf


def _open_npy(path: Path) -> MeasurementFile:
    with open(path, "rb") as fh:
        shape = _read_npy_header(fh)
    if len(shape) != 2 or shape[1] < 2 or shape[0] < 10:
        raise NotAMeasurementError(f"'{path.name}' is not a spectrum file (shape {shape}).")
    notes: list[LoadNote] = [
        (
            "info",
            "Old format (.npy, first version): one spectrum per file. Power in mW recomputed "
            "from dBm (the unit of the third column differs between old files).",
        )
    ]
    raw = _read_sidecar(path, notes)
    if raw is None:
        notes.append(("warn", "No .json for this spectrum: no metadata (frequency, voltage, ...)."))
    meta, more = convert_legacy_metadata(
        raw,
        n_sweeps=1,
        mode=MeasurementMode.SINGLE_SWEEP,
        file_name=path.stem,
        file_format="npy_v1",
        metadata_source="json" if raw is not None else "none",
        has_scope=False,
    )
    notes.extend(more)
    if not _OLD_NPY_NAME.match(path.stem):
        notes.append(("info", f"Unusual name for an old spectrum file: {path.stem}"))
    return MeasurementFile(path, meta, "npy_v1", {"spectra": (1, int(shape[0]), 3)}, notes)
