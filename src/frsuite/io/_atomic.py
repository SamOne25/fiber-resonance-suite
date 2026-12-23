"""Crash-safe file writing helpers.

Files are first written to a temporary file in the same folder, flushed to disk
(``fsync``) and then renamed to the final name. A rename within one folder is atomic
on Windows and POSIX, so a file is either complete or not there at all.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from datetime import date, datetime
from enum import Enum
from pathlib import Path
from typing import IO, Any

import numpy as np

__all__ = ["atomic_write", "json_default", "write_json_atomic", "write_npz_atomic"]


def json_default(obj: Any) -> Any:
    """Make NumPy values, dates, enums and paths JSON serialisable."""
    if isinstance(obj, np.integer):
        return int(obj)
    if isinstance(obj, np.floating):
        value = float(obj)
        return value if np.isfinite(value) else None
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, datetime | date):
        return obj.isoformat()
    if isinstance(obj, Enum):
        return obj.value
    if isinstance(obj, Path):
        return str(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serialisable")


def atomic_write(path: Path, write: Callable[[IO[bytes]], object]) -> None:
    """Write a file atomically.

    Args:
        path: Final file path.
        write: Function that writes the content into the given binary file object.
    """
    path = Path(path)
    tmp = path.with_name(f".{path.name}.tmp")
    try:
        with open(tmp, "wb") as fh:
            write(fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def write_json_atomic(path: Path, data: Any) -> None:
    """Write JSON (UTF-8, indented) atomically."""
    text = json.dumps(data, indent=2, ensure_ascii=False, default=json_default)
    atomic_write(path, lambda fh: fh.write(text.encode("utf-8")))


def write_npz_atomic(path: Path, arrays: dict[str, Any]) -> None:
    """Write a compressed ``.npz`` atomically (no ``.npz`` suffix is appended)."""
    atomic_write(path, lambda fh: np.savez_compressed(fh, **arrays))
