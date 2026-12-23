"""Reading arrays of older or unusual measurement files into the current shapes.

The current format stores ``spectra`` as (sweeps, points, 3), ``scope`` as (sweeps, samples, 5)
and ``peaks`` as (sweeps, 3). Older files deviate in several ways, all handled here:

* a single sweep stored without the sweep axis, e.g. ``spectra`` (points, 3);
* spectra with only wavelength and dBm (2 columns): the mW column is computed;
* scope traces with fewer than four channels: the missing channels become NaN;
* ``scope=None`` saved when no oscilloscope was recorded (a 0-d object array);
* sweeps of different length saved as a NumPy object array (pickle). These are read with a
  restricted unpickler that only accepts NumPy arrays and plain Python types, never
  arbitrary code, and are padded with NaN to a common length;
* arrays without the usual names: oscilloscope snapshots of AIO Control (``data``) or
  ``np.savez`` without names (``arr_0``). Their role is guessed from the number of columns.
"""

from __future__ import annotations

import io
import pickle
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from frsuite.core.model import FloatArray

__all__ = [
    "ALTERNATIVE_KEYS",
    "UnsafeContentError",
    "guess_role",
    "normalize_array",
    "normalized_shape",
    "read_object_member",
    "stack_ragged",
]

ALTERNATIVE_KEYS = (
    "data",
    "arr_0",
    "spectrum",
    "spektren",
    "spektrum",
    "osa",
    "osc",
    "oscilloscope",
)
"""Names of arrays in older files that may hold a spectrum or a scope trace."""

_COLUMNS = {"spectra": 3, "scope": 5, "peaks": 3}


class UnsafeContentError(pickle.UnpicklingError):
    """The file contains Python objects other than arrays and plain values."""


_ALLOWED_GLOBALS = {
    ("numpy", "ndarray"),
    ("numpy", "dtype"),
    ("numpy.core.multiarray", "_reconstruct"),
    ("numpy._core.multiarray", "_reconstruct"),
    ("numpy.core.multiarray", "scalar"),
    ("numpy._core.multiarray", "scalar"),
    ("builtins", "list"),
    ("builtins", "dict"),
    ("builtins", "tuple"),
    ("builtins", "float"),
    ("builtins", "int"),
    ("builtins", "str"),
    ("builtins", "complex"),
    ("collections", "OrderedDict"),
}


class _RestrictedUnpickler(pickle.Unpickler):
    def find_class(self, module: str, name: str) -> Any:
        if (module, name) in _ALLOWED_GLOBALS:
            return super().find_class(module, name)
        raise UnsafeContentError(f"type not allowed in a measurement file: {module}.{name}")


def normalized_shape(key: str, shape: tuple[int, ...]) -> tuple[int, ...] | None:
    """Return the shape after normalisation, or ``None`` if the array cannot be used.

    Args:
        key: ``"spectra"``, ``"scope"`` or ``"peaks"``.
        shape: Shape as stored in the file.
    """
    shape = tuple(int(x) for x in shape)
    ncol = _COLUMNS.get(key)
    if ncol is None:
        return None
    if key == "peaks":
        if len(shape) == 1 and shape[0] >= 3:
            return (1, 3)
        if len(shape) == 2 and shape[1] >= 3:
            return (shape[0], 3)
        return None
    if len(shape) == 2 and shape[0] >= 2 and shape[1] >= 2:
        return (1, shape[0], ncol)
    if len(shape) == 3 and shape[2] >= 2:
        return (shape[0], shape[1], ncol)
    return None


def normalize_array(key: str, data: Any) -> FloatArray:
    """Bring an array into the current shape (see :func:`normalized_shape`)."""
    a = np.asarray(data, dtype=float)
    if key == "peaks":
        if a.ndim == 1:
            a = a[None]
        return np.ascontiguousarray(a[:, :3])
    if a.ndim == 2:
        a = a[None]
    if key == "spectra" and a.shape[2] == 2:
        a = np.concatenate([a, 10.0 ** (a[:, :, 1:2] / 10.0)], axis=2)
    ncol = _COLUMNS[key]
    if a.shape[2] < ncol:
        pad = np.full((*a.shape[:2], ncol - a.shape[2]), np.nan)
        a = np.concatenate([a, pad], axis=2)
    return np.ascontiguousarray(a[:, :, :ncol])


def read_object_member(path: Path, member: str) -> Any:
    """Read an object array (pickle) from an ``.npz`` member with the restricted unpickler.

    Raises:
        UnsafeContentError: If the data contain anything but arrays and plain values.
    """
    with zipfile.ZipFile(path) as zf, zf.open(member + ".npy") as fh:
        version = np.lib.format.read_magic(fh)
        if version == (1, 0):
            np.lib.format.read_array_header_1_0(fh)
        else:
            np.lib.format.read_array_header_2_0(fh)
        return _RestrictedUnpickler(io.BytesIO(fh.read())).load()


def stack_ragged(obj: Any) -> FloatArray:
    """Stack 2-D arrays of different length into (n, max_len, max_cols), padded with NaN."""
    if isinstance(obj, np.ndarray) and obj.dtype != object:
        return np.asarray(obj, dtype=float)
    seq = obj.tolist() if isinstance(obj, np.ndarray) else list(obj)
    items = [np.asarray(x, dtype=float) for x in seq]
    items = [x for x in items if x.ndim == 2]
    if not items:
        raise ValueError("object array without usable 2-D data")
    n = max(x.shape[0] for x in items)
    c = max(x.shape[1] for x in items)
    out = np.full((len(items), n, c), np.nan)
    for i, x in enumerate(items):
        out[i, : x.shape[0], : x.shape[1]] = x
    return out


def guess_role(shape: tuple[int, ...] | None) -> str | None:
    """Guess the role of an unnamed array: 5 columns = scope, 2-4 columns = spectrum."""
    if shape is None or len(shape) not in (2, 3):
        return None
    ncol = shape[-1]
    if ncol == 5:
        return "scope"
    if 2 <= ncol <= 4:
        return "spectra"
    return None
