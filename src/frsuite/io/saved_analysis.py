"""Marked ranges and settings of an analysis, stored next to the measurement (decision E18).

The measurement file is never changed. ``<name>.analysis.json`` lies beside it, works for every
format and can be read without any program::

    {
      "schema": "frsuite-analysis", "schema_version": 1, "edited": "2026-12-26T14:00:00",
      "ranges": [{"from": 2000.1, "to": 2000.3, "unit": "Hz", "kind": "ghost", "text": "note"}],
      "view": {...}, "parameters": {...}
    }

``view`` (settings of the FreqScan view) and ``parameters`` (analysis parameters) are only
stored on request; without them just the ranges are kept.
"""

from __future__ import annotations

import json
import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from frsuite.io._atomic import write_json_atomic

__all__ = [
    "AnalysisStore",
    "SavedAnalysis",
    "ScanRange",
    "analysis_path",
    "load_analysis",
    "save_analysis",
]

SCHEMA = "frsuite-analysis"
VERSION = 1


@dataclass
class ScanRange:
    """Marked part of a scan.

    Attributes:
        start: Lower end.
        stop: Upper end.
        kind: Key of a category, see :mod:`frsuite.io.range_kinds`.
        text: Free note.
        unit: ``"Hz"`` (generator frequency) or ``"sweep"`` (sweep number from 1, if the file
            contains no frequencies).
        kind_name: Name of the category when it was chosen (for a category that is unknown here).
    """

    start: float
    stop: float
    kind: str = "good"
    text: str = ""
    unit: str = "Hz"
    kind_name: str = ""

    def __post_init__(self) -> None:
        """Put the ends in order."""
        self.start, self.stop = min(self.start, self.stop), max(self.start, self.stop)

    def to_dict(self) -> dict[str, Any]:
        """JSON content."""
        out = {
            "from": self.start,
            "to": self.stop,
            "unit": self.unit,
            "kind": self.kind,
            "text": self.text,
        }
        return out | ({"kind_name": self.kind_name} if self.kind_name else {})

    @classmethod
    def from_dict(cls, data: Any) -> ScanRange:
        """Read an entry.

        Raises:
            ValueError: If it has no valid ends.
        """
        try:
            start, stop = float(data["from"]), float(data["to"])
        except (TypeError, KeyError, ValueError) as exc:
            raise ValueError(f"invalid range: {data!r}") from exc
        if not (math.isfinite(start) and math.isfinite(stop)):
            raise ValueError(f"invalid range: {data!r}")
        return cls(
            start,
            stop,
            str(data.get("kind") or "other"),
            str(data.get("text", "")),
            "sweep" if data.get("unit") == "sweep" else "Hz",
            str(data.get("kind_name", "")),
        )


@dataclass
class SavedAnalysis:
    """Content of the analysis file.

    Attributes:
        ranges: Marked ranges.
        view: Settings of the FreqScan view (``None`` = not stored).
        parameters: Analysis parameters used with them (``None`` = not stored).
        param_scan: Choices of the ParamScan view: ``type`` (kind of scan) and ``fit_range``
            with ``fit_setting`` (``None`` = automatic).
        edited: Time of the last change (``None`` = nothing stored yet).
    """

    ranges: list[ScanRange] = field(default_factory=list)
    view: dict[str, Any] | None = None
    parameters: dict[str, Any] | None = None
    param_scan: dict[str, Any] | None = None
    edited: datetime | None = None


def analysis_path(measurement_path: str | Path) -> Path:
    """``…/0002_FreqScan_120000.npz`` → ``…/0002_FreqScan_120000.analysis.json``."""
    p = Path(measurement_path)
    return p.with_name(p.stem + ".analysis.json")


def load_analysis(measurement_path: str | Path) -> SavedAnalysis:
    """Read the analysis file of a measurement (empty if there is none).

    Raises:
        ValueError: If the file exists but cannot be read.
    """
    p = analysis_path(measurement_path)
    if not p.exists():
        return SavedAnalysis()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("schema") != SCHEMA:
            raise ValueError("not an analysis file")
        if int(data.get("schema_version", 1)) > VERSION:
            raise ValueError("written by a newer program version")
        ranges = [ScanRange.from_dict(r) for r in data.get("ranges") or []]
        stamp = data.get("edited")
        edited = datetime.fromisoformat(stamp) if isinstance(stamp, str) else datetime.now()
    except (OSError, TypeError, ValueError) as exc:
        raise ValueError(f"analysis file {p.name} cannot be read: {exc}") from exc
    view, parameters, param_scan = (
        value if isinstance(value, dict) else None
        for value in (data.get("view"), data.get("parameters"), data.get("param_scan"))
    )
    return SavedAnalysis(ranges, view, parameters, param_scan, edited)


def save_analysis(measurement_path: str | Path, analysis: SavedAnalysis) -> Path:
    """Write the analysis file atomically (the measurement file is not touched)."""
    analysis.edited = datetime.now()
    out: dict[str, Any] = {
        "schema": SCHEMA,
        "schema_version": VERSION,
        "edited": analysis.edited.isoformat(timespec="seconds"),
        "ranges": [r.to_dict() for r in analysis.ranges],
    }
    if analysis.view is not None:
        out["view"] = analysis.view
    if analysis.parameters is not None:
        out["parameters"] = analysis.parameters
    if analysis.param_scan is not None:
        out["param_scan"] = analysis.param_scan
    p = analysis_path(measurement_path)
    write_json_atomic(p, out)
    return p


class AnalysisStore:
    """Analysis files of the opened measurements; one object for all views.

    Args:
        notify: Shows a message ``(level, text)``.
    """

    def __init__(self, notify: Callable[[str, str], None]) -> None:
        """Create an empty store."""
        self.notify = notify
        self._saved: dict[Path, SavedAnalysis] = {}
        self._unreadable: set[Path] = set()

    def get(self, measurement_path: str | Path) -> SavedAnalysis:
        """Stored analysis (read once); empty if there is none or it cannot be read."""
        path = Path(measurement_path)
        if path not in self._saved:
            try:
                self._saved[path] = load_analysis(path)
            except ValueError as exc:
                self._unreadable.add(path)
                self._saved[path] = SavedAnalysis()
                self.notify("warning", str(exc))
        return self._saved[path]

    def write(self, measurement_path: str | Path) -> bool:
        """Store the analysis of a measurement; False (with a message) if that fails."""
        path = Path(measurement_path)
        if path in self._unreadable:  # never overwrite what cannot be read
            self.notify("error", "Not saved: rename or delete the unreadable analysis file first")
            return False
        try:
            save_analysis(path, self.get(path))
        except OSError as exc:
            self.notify("error", f"The analysis cannot be saved: {exc}")
            return False
        return True

    def keep_only(self, paths: Iterable[str | Path]) -> None:
        """Forget closed measurements."""
        keep = {Path(p) for p in paths}
        self._saved = {k: v for k, v in self._saved.items() if k in keep}
        self._unreadable &= keep
