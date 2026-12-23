"""File and folder names of measurements.

Layout (unchanged from the previous program, base folder freely selectable)::

    <base>/<YYYYMMDD>/<Label>/NNNN_<Label>_HHMMSS.npz   (+ .json)
    <base>/<YYYYMMDD>/<Label>/DEMO_NNNN_<Label>_HHMMSS.npz   (demo mode)

``NNNN`` is a running number per folder. Existing files are never overwritten: if a name
is taken (also by an unfinished measurement ``*.partial``), the next number is used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from frsuite.core.model import MeasurementMode

__all__ = ["ParsedName", "measurement_folder", "next_measurement_stem", "parse_measurement_name"]

DEMO_PREFIX = "DEMO_"
_NAME_RE = re.compile(r"^(?P<demo>DEMO_)?(?P<nr>\d{4})_(?P<label>[A-Za-z]+)_(?P<time>\d{6})$")


@dataclass(frozen=True)
class ParsedName:
    """Parts of a measurement file name such as ``0002_FreqScan_120000``."""

    number: int
    label: str
    time: str
    demo: bool

    @property
    def mode(self) -> MeasurementMode:
        """Measurement mode derived from the label (old and new labels)."""
        return MeasurementMode.from_legacy_name(self.label)


def parse_measurement_name(stem: str) -> ParsedName | None:
    """Parse a file name stem; returns ``None`` if it does not follow the scheme."""
    m = _NAME_RE.match(stem)
    if m is None:
        return None
    return ParsedName(int(m["nr"]), m["label"], m["time"], bool(m["demo"]))


def measurement_folder(base_dir: Path, mode: MeasurementMode, when: datetime) -> Path:
    """Return ``<base>/<YYYYMMDD>/<Label>`` (not created)."""
    return Path(base_dir) / when.strftime("%Y%m%d") / mode.label


def _taken_numbers(folder: Path) -> set[int]:
    numbers: set[int] = set()
    if not folder.is_dir():
        return numbers
    for entry in folder.iterdir():
        stem = entry.name
        for suffix in (".npz", ".json", ".partial"):
            if stem.endswith(suffix):
                stem = stem[: -len(suffix)]
                break
        parsed = parse_measurement_name(stem)
        if parsed is not None:
            numbers.add(parsed.number)
    return numbers


def next_measurement_stem(
    base_dir: Path, mode: MeasurementMode, when: datetime, *, demo: bool = False
) -> Path:
    """Return a free path stem (folder / name without suffix) for a new measurement.

    The folder is created. The number is one higher than the highest number in the
    folder, so names are never reused, even after files were deleted in between.

    Args:
        base_dir: Base folder chosen by the user.
        mode: Measurement mode (determines the sub-folder and label).
        when: Start time (date folder and ``HHMMSS`` part).
        demo: Prefix the name with ``DEMO_``.

    Returns:
        Path without suffix, e.g. ``<base>/20261206/FreqScan/0003_FreqScan_120000``.
    """
    folder = measurement_folder(base_dir, mode, when)
    folder.mkdir(parents=True, exist_ok=True)
    number = max(_taken_numbers(folder), default=0) + 1
    while True:
        name = f"{DEMO_PREFIX if demo else ''}{number:04d}_{mode.label}_{when:%H%M%S}"
        stem = folder / name
        if not any(stem.with_name(stem.name + s).exists() for s in (".npz", ".json", ".partial")):
            return stem
        number += 1
