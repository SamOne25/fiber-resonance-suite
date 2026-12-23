"""CSV export of raw data and of results.

Two exports exist on purpose:

* **Raw data** (:func:`export_raw`): the measured curves themselves (spectrum: wavelength, dBm,
  mW; scope: time, CH1-CH4), one block of columns per sweep, without any analysis. Metadata can
  be written above the data, into a separate file, or left out.
* **Results** (:func:`export_results`): a table of calculated values (one row per sweep or
  per peak), as produced by the analysis.

The default format suits a German Excel: semicolon as separator, decimal comma, UTF-8 with
BOM. Numbers are written lossless (shortest exact representation, no rounding); NaN and
missing values become empty cells.

Raw data layout (``name.csv``; scope traces go to ``name_scope.csv``)::

    Fiber Resonance Suite raw data export; created 2026-12-13 22:10:05
    0002_FreqScan_120000 #1 ;              ;             ; 0002_FreqScan_120000 #2 ; ...
    generator.frequency [Hz]; 2000,4      ;             ; generator.frequency [Hz]; ...   (metadata)
    ...
    (empty line)
    wavelength [nm]         ; power [dBm] ; power [mW]  ; wavelength [nm]         ; ...
    1549,5                  ; -61,23      ; 7,53e-07    ; ...
"""

from __future__ import annotations

import csv
import enum
import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np

from frsuite.core.model import ChannelRole, FloatArray, Quantity
from frsuite.io.files import MeasurementFile

__all__ = [
    "CsvFormat",
    "MetadataPlacement",
    "export_metadata",
    "export_raw",
    "export_results",
    "format_value",
    "sweep_metadata",
]

SPECTRUM_COLUMNS = ("wavelength [nm]", "power [dBm]", "power [mW]")
SCOPE_COLUMNS = ("time [s]", "CH1 [V]", "CH2 [V]", "CH3 [V]", "CH4 [V]")


class MetadataPlacement(enum.StrEnum):
    """Where the metadata go in a raw data export."""

    HEADER = "header"
    """Above the data in the same file."""
    FILE = "file"
    """In a separate file ``<name>_metadata.csv`` (file; sweep; parameter; value; unit)."""
    NONE = "none"
    """Not exported."""


@dataclass(frozen=True)
class CsvFormat:
    """Number and file format of a CSV export.

    Attributes:
        decimal: Decimal separator, ``","`` (default, German) or ``"."``.
        delimiter: Field separator; ``";"`` by default (required with decimal comma).
        encoding: ``utf-8-sig`` (with BOM) so that Excel recognises umlauts and units.
    """

    decimal: str = ","
    delimiter: str = ";"
    encoding: str = "utf-8-sig"

    def __post_init__(self) -> None:
        if self.decimal not in (",", "."):
            raise ValueError("decimal must be ',' or '.'")
        if self.decimal == self.delimiter:
            raise ValueError("decimal separator and field separator must differ")


def format_value(value: Any, fmt: CsvFormat = CsvFormat()) -> str:
    """Format one cell: numbers lossless with the chosen decimal separator, NaN/None empty."""
    if value is None:
        return ""
    if isinstance(value, Quantity):
        return format_value(value.value, fmt)
    if isinstance(value, bool | np.bool_):
        return "true" if value else "false"
    if isinstance(value, int | np.integer):
        return str(int(value))
    if isinstance(value, float | np.floating):
        f = float(value)
        if not math.isfinite(f):
            return ""
        text = repr(f)
        if text.endswith(".0"):
            text = text[:-2]
        return text.replace(".", ",") if fmt.decimal == "," else text
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return str(value)


# --------------------------------------------------------------------------- metadata
MetaRow = tuple[str, Any, str]
"""(parameter, value, unit)."""


def sweep_metadata(mf: MeasurementFile, index: int) -> list[MetaRow]:
    """All metadata of one sweep as (parameter, value, unit), in a stable order.

    Parameters are named ``group.key`` (e.g. ``osa.resolution``). Values that are not OK carry
    their status in the unit column (e.g. ``Hz (missing)``) so that nothing is silently lost.
    """
    meta = mf.meta
    rows: list[MetaRow] = [
        ("file", mf.name, ""),
        ("mode", meta.mode.value, ""),
        ("format", mf.format, ""),
    ]
    if index < len(meta.sweeps):
        sweep = meta.sweeps[index]
        rows.append(("sweep", sweep.index + 1, ""))
        if sweep.label:
            rows.append(("label", sweep.label, ""))
        if sweep.note:
            rows.append(("note", sweep.note, ""))
        if sweep.started:
            rows.append(("started", sweep.started, ""))
        if sweep.finished:
            rows.append(("finished", sweep.finished, ""))
        for group in sorted(sweep.settings):
            for key, q in sorted(sweep.settings[group].items()):
                unit = q.unit
                if not q.ok:
                    unit = f"{unit} ({q.status.value})".strip()
                elif q.approximate:
                    unit = f"{unit} (approx.)".strip()
                rows.append((f"{group}.{key}", q.value, unit))
        for key, q in sorted(sweep.results.items()):
            rows.append((f"result.{key}", q.value, q.unit))
    for key, q in sorted(meta.setup.items()):
        rows.append((f"setup.{key}", q.value, q.unit))
    for ch in meta.channels:
        if ch.recorded or ch.role is not ChannelRole.UNUSED:
            rows.append((f"channel.{ch.channel}", f"{ch.name or ''} ({ch.role.value})".strip(), ""))
    return rows


# --------------------------------------------------------------------------- raw data
@dataclass
class _Block:
    label: str
    columns: list[str]
    data: FloatArray
    meta: list[MetaRow]


def _scope_columns(mf: MeasurementFile) -> list[str]:
    cols = list(SCOPE_COLUMNS)
    for ch in mf.meta.channels:
        if ch.channel.upper() in ("CH1", "CH2", "CH3", "CH4") and ch.role is not ChannelRole.UNUSED:
            nr = int(ch.channel[2:])
            name = ch.name or ch.role.value
            cols[nr] = f"{ch.channel.upper()} {name} [V]"
    return cols


def _blocks(
    selection: Sequence[tuple[MeasurementFile, int]], kind: str, empty_channels: bool
) -> list[_Block]:
    out = []
    for mf, index in selection:
        if kind == "spectra":
            data = mf.sweep_spectrum(index)
            cols = list(SPECTRUM_COLUMNS)
        else:
            data = mf.sweep_scope(index)
            cols = _scope_columns(mf)
        if data is None:
            continue
        if kind == "scope" and not empty_channels:
            keep = [0] + [c for c in range(1, data.shape[1]) if not np.all(np.isnan(data[:, c]))]
            data = data[:, keep]
            cols = [cols[c] for c in keep]
        out.append(_Block(f"{mf.name} #{index + 1}", cols, data, sweep_metadata(mf, index)))
    return out


def _write_blocks(path: Path, blocks: list[_Block], fmt: CsvFormat, with_meta: bool) -> None:
    with open(path, "w", newline="", encoding=fmt.encoding) as fh:
        w = csv.writer(fh, delimiter=fmt.delimiter)
        created = f"{datetime.now():%Y-%m-%d %H:%M:%S}"
        w.writerow([f"Fiber Resonance Suite raw data export; created {created}"])
        head: list[str] = []
        for b in blocks:
            head += [b.label] + [""] * (len(b.columns) - 1)
        w.writerow(head)
        if with_meta:
            order: list[str] = []
            for b in blocks:
                for name, _v, _u in b.meta:
                    if name not in order and name not in ("file", "sweep"):
                        order.append(name)
            lookups = [{name: (v, u) for name, v, u in b.meta} for b in blocks]
            for name in order:
                row: list[str] = []
                for b, lookup in zip(blocks, lookups, strict=True):
                    width = len(b.columns)
                    if name in lookup:
                        v, u = lookup[name]
                        cells = [f"{name} [{u}]" if u else name, format_value(v, fmt)]
                    else:
                        cells = ["", ""]
                    row += (cells + [""] * width)[:width] if width >= 2 else [cells[1]]
                w.writerow(row)
            w.writerow([])
        cols: list[str] = []
        for b in blocks:
            cols += b.columns
        w.writerow(cols)
        n = max(b.data.shape[0] for b in blocks)
        for i in range(n):
            row = []
            for b in blocks:
                width = len(b.columns)
                if i < b.data.shape[0]:
                    row += [format_value(x, fmt) for x in b.data[i, :width]]
                else:
                    row += [""] * width
            w.writerow(row)


def _write_metadata_file(
    path: Path, selection: Sequence[tuple[MeasurementFile, int]], fmt: CsvFormat
) -> None:
    with open(path, "w", newline="", encoding=fmt.encoding) as fh:
        w = csv.writer(fh, delimiter=fmt.delimiter)
        w.writerow(["file", "sweep", "parameter", "value", "unit"])
        for mf, index in selection:
            for name, v, u in sweep_metadata(mf, index):
                if name in ("file", "sweep"):
                    continue
                w.writerow([mf.name, index + 1, name, format_value(v, fmt), u])
        seen: set[Path] = set()
        for mf, _ in selection:
            if mf.path in seen:
                continue
            seen.add(mf.path)
            for level, text in mf.notes:
                w.writerow([mf.name, "", f"load note ({level})", text, ""])


def export_metadata(
    path: str | Path,
    selection: Iterable[tuple[MeasurementFile, int]],
    *,
    fmt: CsvFormat = CsvFormat(),
) -> Path:
    """Write the metadata of the selected sweeps (one value per row) to a CSV file."""
    target = Path(path)
    _write_metadata_file(target, list(selection), fmt)
    return target


def export_raw(
    path: str | Path,
    selection: Iterable[tuple[MeasurementFile, int]],
    *,
    fmt: CsvFormat = CsvFormat(),
    metadata: MetadataPlacement | str = MetadataPlacement.HEADER,
    scope: bool = True,
    empty_channels: bool = False,
) -> list[Path]:
    """Export the raw data of the selected sweeps.

    Args:
        path: Target file ``.../name.csv``; scope and metadata files are written next to it.
        selection: (file, zero-based sweep index) pairs, in the order of the columns.
        fmt: Number and file format (default: semicolon and decimal comma).
        metadata: Where the metadata go (header, separate file, none).
        scope: Also export scope traces if present.
        empty_channels: Write scope channels that contain only NaN as empty columns.

    Returns:
        The files written.

    Raises:
        ValueError: If the selection contains neither spectra nor scope traces.
    """
    sel = list(selection)
    placement = MetadataPlacement(metadata)
    target = Path(path)
    stem = target.with_suffix("")
    spectra = _blocks(sel, "spectra", empty_channels)
    traces = _blocks(sel, "scope", empty_channels) if scope else []
    if not spectra and not traces:
        raise ValueError("The selected sweeps contain no raw data (neither spectrum nor scope).")
    with_meta = placement is MetadataPlacement.HEADER
    written: list[Path] = []
    if spectra:
        p = stem.with_name(stem.name + ".csv")
        _write_blocks(p, spectra, fmt, with_meta)
        written.append(p)
    if traces:
        p = stem.with_name(stem.name + ("_scope.csv" if spectra else ".csv"))
        _write_blocks(p, traces, fmt, with_meta)
        written.append(p)
    if placement is MetadataPlacement.FILE:
        p = stem.with_name(stem.name + "_metadata.csv")
        _write_metadata_file(p, sel, fmt)
        written.append(p)
    return written


# --------------------------------------------------------------------------- results
def export_results(
    path: str | Path,
    rows: Sequence[Mapping[str, Any]],
    *,
    fmt: CsvFormat = CsvFormat(),
    columns: Sequence[str] | None = None,
    parameters: Mapping[str, Any] | None = None,
) -> Path:
    """Export a results table (one dictionary per row).

    Args:
        path: Target file.
        rows: Table rows; keys are column names.
        fmt: Number and file format.
        columns: Column order; default: keys in order of first appearance.
        parameters: Analysis parameters used; written above the table (decision B13/E11).

    Returns:
        The file written.
    """
    if columns is None:
        seen: dict[str, None] = {}
        for r in rows:
            for k in r:
                seen.setdefault(k, None)
        columns = list(seen)
    target = Path(path)
    with open(target, "w", newline="", encoding=fmt.encoding) as fh:
        w = csv.writer(fh, delimiter=fmt.delimiter)
        if parameters:
            w.writerow(["parameter", "value"])
            for k, v in parameters.items():
                w.writerow([k, format_value(v, fmt)])
            w.writerow([])
        w.writerow(list(columns))
        for r in rows:
            w.writerow([format_value(r.get(c), fmt) for c in columns])
    return target
