"""Evaluate many measurements at once: PDF report per file and tables of the whole folder.

No Qt here: :func:`run_batch` is called in a worker thread by the dialog and works in scripts
too. A file that cannot be evaluated is reported and never stops the others.

Output folder::

    <name>_report.pdf      one per measurement (subfolders of the measurements are kept)
    summary.csv / .xlsx    one row per measurement
    all_sweeps.csv / .xlsx one row per sweep
    gratings.csv / .xlsx   one row per grating
"""

from __future__ import annotations

import logging
import os
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from frsuite import __version__
from frsuite.analysis.sensing import Calibration
from frsuite.apps.analyze.compute import AnalysisParams, grating_rows, result_row
from frsuite.apps.analyze.report import Cancelled, evaluate_file, summary_row, write_report
from frsuite.io import NotAMeasurementError, open_measurement
from frsuite.io.export_csv import CsvFormat, export_results
from frsuite.io.journal import PARTIAL_SUFFIX

__all__ = ["BatchOptions", "BatchResult", "FileResult", "find_measurements", "run_batch"]

log = logging.getLogger(__name__)


@dataclass
class BatchOptions:
    """What is written.

    Attributes:
        pdf: A PDF report per measurement.
        tables: ``"csv"``, ``"xlsx"`` or ``""`` (no tables).
        decimal: Decimal separator of the CSV files.
    """

    pdf: bool = True
    tables: str = "csv"
    decimal: str = ","


@dataclass
class FileResult:
    """Outcome for one file: ``state`` is ``ok``, ``skipped`` or ``failed``."""

    path: Path
    state: str
    text: str = ""
    report: Path | None = None


@dataclass
class BatchResult:
    """Outcome of a run."""

    files: list[FileResult] = field(default_factory=list)
    tables: list[Path] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    cancelled: bool = False

    def count(self, state: str) -> int:
        """Number of files with a state."""
        return sum(1 for f in self.files if f.state == state)


def find_measurements(folder: Path, recursive: bool = True) -> list[Path]:
    """Measurement files in a folder; unfinished journals are left out."""
    walk = folder.rglob if recursive else folder.glob
    found = [p for pattern in ("*.npz", "*.npy") for p in walk(pattern) if p.is_file()]
    return sorted(
        p
        for p in found
        if not any(part.endswith(PARTIAL_SUFFIX) for part in p.relative_to(folder).parts[:-1])
    )


def _targets(paths: Sequence[Path], out: Path) -> list[Path]:
    """Report path per file: subfolders are kept, equal names get a number."""
    try:
        base = Path(os.path.commonpath([p.resolve().parent for p in paths]))
    except ValueError:  # different drives
        base = None
    used: set[str] = set()
    result = []
    for p in paths:
        sub = p.resolve().parent.relative_to(base) if base is not None else Path()
        target = out / sub / f"{p.stem}_report.pdf"
        k = 2
        while str(target).lower() in used:
            target = out / sub / f"{p.stem}_{k}_report.pdf"
            k += 1
        used.add(str(target).lower())
        result.append(target)
    return result


def run_batch(
    paths: Iterable[Path],
    out: Path,
    params: AnalysisParams,
    calibrations: Sequence[Calibration] = (),
    options: BatchOptions | None = None,
    progress: Callable[[int, FileResult | None], None] = lambda _k, _r: None,
    cancelled: Callable[[], bool] = lambda: False,
) -> BatchResult:
    """Evaluate files one after another and write reports and tables.

    Args:
        paths: Measurement files.
        out: Output folder (created if needed).
        params: Analysis parameters for all files.
        calibrations: Temperature / strain calibrations.
        options: What is written.
        progress: Called with the index before (``None``) and after every file.
        cancelled: Checked between the sweeps; the tables of the files done so far are written.

    Raises:
        OSError: If the output folder cannot be created.
    """
    opt = options or BatchOptions()
    files = [Path(p) for p in paths]
    out.mkdir(parents=True, exist_ok=True)
    result = BatchResult()
    summary: list[dict[str, Any]] = []
    sweeps: list[dict[str, Any]] = []
    gratings: list[dict[str, Any]] = []
    for k, (path, target) in enumerate(
        zip(files, _targets(files, out) if files else [], strict=True)
    ):
        if cancelled():
            result.cancelled = True
            break
        progress(k, None)
        try:
            mf = open_measurement(path)
            res = evaluate_file(mf, params, calibrations, cancelled)
            row = summary_row(res)
            fr = FileResult(path, "ok", _short(row))
            if opt.pdf:
                try:
                    fr.report = write_report(res, target)
                except OSError as exc:
                    fr = FileResult(path, "failed", f"report not written: {exc}")
            summary.append({**row, "folder": str(path.parent)})
            sweeps += [result_row(e) for e in res.evals]
            gratings += [{"file": mf.name, **g} for g in grating_rows(res.sel, res.gratings)]
        except Cancelled:
            result.cancelled = True
            break
        except NotAMeasurementError:
            fr = FileResult(path, "skipped", "not a spectrum file")
        except Exception as exc:  # one bad file must not stop the others
            log.warning("Evaluation of %s failed", path, exc_info=True)
            fr = FileResult(path, "failed", str(exc) or type(exc).__name__)
        result.files.append(fr)
        progress(k, fr)
    if opt.tables:
        header = {
            "export": f"Fiber Resonance Suite {__version__}, {datetime.now():%Y-%m-%d %H:%M:%S}",
            "files": len(summary),
            **params.as_parameters(),
        }
        for name, rows in (("summary", summary), ("all_sweeps", sweeps), ("gratings", gratings)):
            if not rows:
                continue
            try:
                result.tables.append(_write_table(out / name, rows, header, opt))
            except (OSError, ImportError) as exc:
                result.errors.append(f"{name}: {exc}")
    log.info(
        "Folder evaluated: %d ok, %d failed, %d skipped, output in %s",
        result.count("ok"),
        result.count("failed"),
        result.count("skipped"),
        out,
    )
    return result


def _short(row: dict[str, Any]) -> str:
    return f"{row['sweeps']} sweep(s), {row['lasing sweeps']} lasing, {row['FBGs']} FBG(s)"


def _write_table(
    stem: Path, rows: list[dict[str, Any]], header: dict[str, Any], opt: BatchOptions
) -> Path:
    if opt.tables == "xlsx":
        from frsuite.io.export_xlsx import export_results_xlsx

        return export_results_xlsx(stem.with_suffix(".xlsx"), rows, header)
    fmt = CsvFormat(decimal=opt.decimal)
    return export_results(stem.with_suffix(".csv"), rows, fmt=fmt, parameters=header)
