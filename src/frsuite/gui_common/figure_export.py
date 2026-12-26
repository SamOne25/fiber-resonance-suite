"""Publication figures: the pyqtgraph plots on screen redrawn with Matplotlib (decision A4).

:func:`export_figure` takes the plot widgets of a view, copies every curve, scatter, line
and image with its colour, the axis labels, ranges, log modes and the legend into a
Matplotlib figure and saves it (PNG and/or PDF, SVG). The figure is drawn without a screen
(``Agg``), so it looks the same on every computer.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pyqtgraph as pg

__all__ = ["export_figure", "figure_from_plots"]


def _color(pen_or_brush: Any) -> tuple[float, float, float, float] | None:
    try:
        c = pen_or_brush.color()
    except AttributeError:
        return None
    return (c.redF(), c.greenF(), c.blueF(), c.alphaF())


def _filled(brush: Any) -> bool:
    from PySide6.QtCore import Qt

    return bool(pg.mkBrush(brush).style() != Qt.BrushStyle.NoBrush)


def _style(pen: Any) -> str:
    from PySide6.QtCore import Qt

    try:
        s = pen.style()
    except AttributeError:
        return "-"
    if s == Qt.PenStyle.NoPen:
        return "none"
    return {Qt.PenStyle.DashLine: "--", Qt.PenStyle.DotLine: ":"}.get(s, "-")


def _label(axis: Any) -> str:
    text = axis.labelText or ""
    units = axis.labelUnits or ""
    return f"{text} [{units}]" if units else text


def _strip_html(text: str) -> str:
    import re

    return re.sub(r"<[^>]+>", "", text or "")


def figure_from_plots(plots: Sequence[Any], width_cm: float = 16.0, title: str = "") -> Any:
    """Matplotlib figure with one panel per pyqtgraph plot (top to bottom)."""
    from matplotlib.figure import Figure

    n = max(1, len(plots))
    fig = Figure(figsize=(width_cm / 2.54, width_cm / 2.54 * (0.55 + 0.35 * (n - 1))))
    fig.set_layout_engine("constrained")
    axes = fig.subplots(n, 1, squeeze=False)[:, 0]
    if title:
        fig.suptitle(title, fontsize=10)
    for ax, widget in zip(axes, plots, strict=False):
        item = widget.getPlotItem() if hasattr(widget, "getPlotItem") else widget
        _copy_plot(item, ax)
    return fig


def _copy_plot(item: Any, ax: Any) -> None:
    log_x, log_y = item.ctrl.logXCheck.isChecked(), item.ctrl.logYCheck.isChecked()
    vb = item.getViewBox()
    labelled = False
    for child in item.items:
        if not child.isVisible():
            continue
        if isinstance(child, pg.PlotDataItem):
            x, y = child.getOriginalDataset()
            if x is None or y is None or len(x) == 0:
                continue
            opts = child.opts
            name = opts.get("name")
            color = _color(pg.mkPen(opts.get("pen")))
            ls = _style(pg.mkPen(opts.get("pen")))
            marker = None
            if opts.get("symbol") is not None:
                marker = {
                    "o": "o",
                    "s": "s",
                    "t": "v",
                    "t1": "^",
                    "d": "D",
                    "x": "x",
                    "+": "+",
                }.get(str(opts.get("symbol")), "o")
            brush = opts.get("symbolBrush")
            if marker and isinstance(brush, (list, tuple)) and len(brush) == len(x):
                # one brush per point (e.g. filled above the threshold, open below)
                faces = [
                    _color(pg.mkBrush(b)) if _filled(b) else (1.0, 1.0, 1.0, 1.0) for b in brush
                ]
                edge = _color(pg.mkPen(opts.get("symbolPen"))) or color
                ax.scatter(x, y, s=14, c=faces, edgecolors=[edge], marker=marker, zorder=3)
                marker, brush = None, None
            mcolor = (_color(pg.mkBrush(brush)) if brush is not None else None) or color
            ax.plot(
                x,
                y,
                linestyle="none" if opts.get("pen") is None else ls,
                color=color,
                marker=marker,
                markersize=4 if marker else 0,
                markerfacecolor=mcolor,
                lw=1.0,
                label=name,
            )
            labelled = labelled or bool(name)
        elif isinstance(child, pg.ScatterPlotItem):
            pts = child.data
            if len(pts) == 0:
                continue
            brushes = [_color(b) for b in pts["brush"]] if "brush" in pts.dtype.names else None
            ax.scatter(
                pts["x"],
                pts["y"],
                s=12,
                c=brushes if brushes and all(b is not None for b in brushes) else None,
                marker="v" if child.opts.get("symbol") == "t" else "o",
                zorder=3,
            )
        elif isinstance(child, pg.InfiniteLine):
            color = _color(child.pen)
            if child.angle == 90:
                ax.axvline(child.value(), color=color, ls=_style(child.pen), lw=0.8)
            else:
                ax.axhline(child.value(), color=color, ls=_style(child.pen), lw=0.8)
        elif isinstance(child, pg.LinearRegionItem):
            lo, hi = child.getRegion()
            ax.axvspan(lo, hi, color=_color(child.brush) or (0.5, 0.5, 0.5, 0.2), lw=0)
        elif isinstance(child, pg.ImageItem) and child.image is not None:
            r = child.mapRectToParent(child.boundingRect())
            img = np.asarray(child.image, dtype=float).T
            ax.imshow(
                img,
                origin="lower",
                aspect="auto",
                extent=(r.left(), r.right(), r.top(), r.bottom()),
                cmap="viridis",
            )
    (x0, x1), (y0, y1) = vb.viewRange()
    if log_x:
        ax.set_xscale("log")
        x0, x1 = 10**x0, 10**x1
    if log_y:
        ax.set_yscale("log")
        y0, y1 = 10**y0, 10**y1
    ax.set_xlim(x0, x1)
    ax.set_ylim(y0, y1)
    ax.set_xlabel(_label(item.getAxis("bottom")))
    ax.set_ylabel(_label(item.getAxis("left")))
    title = _strip_html(item.titleLabel.text) if item.titleLabel.isVisible() else ""
    if title:
        ax.set_title(title, fontsize=9)
    if item.ctrl.xGridCheck.isChecked() or item.ctrl.yGridCheck.isChecked():
        ax.grid(True, alpha=0.3)
    legend = item.legend
    if labelled and (legend is None or legend.isVisible()):
        # a view can ask for a corner (``export_loc``); otherwise Matplotlib finds free space
        ax.legend(fontsize=7, frameon=False, loc=getattr(legend, "export_loc", "best"))


def export_figure(
    plots: Sequence[Any],
    path: str | Path,
    formats: Sequence[str] = ("png", "pdf"),
    width_cm: float = 16.0,
    title: str = "",
    dpi: int = 300,
) -> list[Path]:
    """Save the plots as a Matplotlib figure in each format; returns the files written."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    fig = figure_from_plots(plots, width_cm, title)
    FigureCanvasAgg(fig)
    stem = Path(path).with_suffix("")
    out: list[Path] = []
    for fmt in formats:
        target = stem.with_suffix("." + fmt)
        fig.savefig(target, dpi=dpi)
        out.append(target)
    return out
