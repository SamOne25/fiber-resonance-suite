"""Excel export of a results table (decision B13; needs ``openpyxl``).

Sheets: *Results* (one row per entry), *Parameters* (analysis parameters used) and, if
requested, *Metadata* (file, sweep, group, name, value, unit, status of every stored value).
Numbers are written as numbers, so Excel shows them in the local format.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

from frsuite.io.files import MeasurementFile

__all__ = ["export_results_xlsx", "metadata_rows"]


def _cell(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, bool | int | str):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f if math.isfinite(f) else None


def metadata_rows(sel: Iterable[tuple[MeasurementFile, int]]) -> list[list[Any]]:
    """Rows (file, sweep, group, name, value, unit, status) of all stored sweep values."""
    out: list[list[Any]] = []
    for mf, i in sel:
        rec = mf.meta.sweeps[i] if i < len(mf.meta.sweeps) else None
        if rec is None:
            continue
        for group, values in rec.settings.items():
            for key, q in values.items():
                out.append([mf.name, i + 1, group, key, q.value, q.unit, q.status.value])
        for key, q in rec.results.items():
            out.append([mf.name, i + 1, "results", key, q.value, q.unit, q.status.value])
    return out


def export_results_xlsx(
    path: str | Path,
    rows: Sequence[Mapping[str, Any]],
    parameters: Mapping[str, Any] | None = None,
    metadata: Sequence[Sequence[Any]] | None = None,
    columns: Sequence[str] | None = None,
) -> Path:
    """Write the workbook and return its path.

    Raises:
        ImportError: If ``openpyxl`` is not installed.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font

    if columns is None:
        seen: dict[str, None] = {}
        for r in rows:
            for k in r:
                seen.setdefault(k, None)
        columns = list(seen)
    wb = Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Results"
    ws.append(list(columns))
    for r in rows:
        ws.append([_cell(r.get(c)) for c in columns])
    for c in ws[1]:
        c.font = Font(bold=True)
    ws.freeze_panes = "A2"
    if parameters:
        wp = wb.create_sheet("Parameters")
        wp.append(["parameter", "value"])
        for k, v in parameters.items():
            wp.append([k, _cell(v)])
        for c in wp[1]:
            c.font = Font(bold=True)
        wp.column_dimensions["A"].width = 40
    if metadata is not None:
        wm = wb.create_sheet("Metadata")
        wm.append(["file", "sweep", "group", "name", "value", "unit", "status"])
        for row in metadata:
            wm.append([_cell(v) for v in row])
        for c in wm[1]:
            c.font = Font(bold=True)
    target = Path(path)
    wb.save(target)
    return target
