"""Readable explanation of every result: "How was this calculated?" (decision E11).

The analysis functions record a :class:`~frsuite.analysis.protocol.ProcessingLog` for every
result (method, formula, parameters, intermediate values, warnings). This module collects the
logs of one sweep, adds the steps that are combined in :mod:`frsuite.apps.analyze.compute`
(harmonic and length, pulse energy and peak power, lasing classification) and renders them as
HTML for the dialog and as text for the clipboard.

Every section names the chapter of ``docs/calculations.md`` that describes the method; the
HTML contains a link ``help:calculations.md#<chapter>`` that the GUI opens in the help panel.

No Qt here, so the explanations are tested without a display.
"""

from __future__ import annotations

import html
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from frsuite.analysis.protocol import ProcessingLog
from frsuite.analysis.pulse import SHAPE_FACTORS
from frsuite.analysis.resonator import C0, path_factor
from frsuite.apps.analyze.compute import (
    AnalysisParams,
    SweepEval,
    effective_rbw,
    setting,
    sweep_label,
)

__all__ = ["DOC_CHAPTERS", "Explanation", "explain_sweep", "sweep_title", "to_html", "to_text"]

DOC_CHAPTERS = {
    "limit": "1. Detection limit and noise floor",
    "peak": "2. Peak wavelength",
    "width": "3. Line shapes and widths",
    "spectrum": "4. Spectrum evaluation",
    "pulse": "5. Pulses, energy, peak power",
    "resonator": "6. Resonator",
    "freqscan": "7. Frequency scan",
    "series": "8. Classification, multi-peak, series",
    "finder": "9. FBG finder",
    "sensing": "10. Temperature and strain",
}
"""Short name → heading (without the module name) in ``docs/calculations.md``."""


@dataclass
class Explanation:
    """One block of the explanation.

    Attributes:
        title: Heading, e.g. "Peak wavelength".
        method: Method used.
        formula: Formula as readable text.
        params: Parameters used (name → value).
        steps: Intermediate values and results as (name, value, unit).
        warnings: Limitations of this result.
        doc: Key of :data:`DOC_CHAPTERS` (chapter of the calculation reference).
    """

    title: str
    method: str = ""
    formula: str = ""
    params: dict[str, Any] = field(default_factory=dict)
    steps: list[tuple[str, Any, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    doc: str = ""

    @classmethod
    def from_log(cls, title: str, log: ProcessingLog, doc: str = "") -> Explanation:
        """Explanation from a processing log of the analysis library."""
        return cls(
            title,
            log.method,
            log.formula,
            dict(log.params),
            list(log.steps),
            list(log.warnings),
            doc,
        )


def _num(v: Any) -> str:
    if v is None:
        return "–"
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, float | np.floating):
        x = float(v)
        if not math.isfinite(x):
            return "–"
        if x != 0 and (abs(x) >= 1e7 or abs(x) < 1e-3):
            return f"{x:.6g}"
        return f"{x:.8g}"
    if isinstance(v, tuple | list):
        return ", ".join(_num(x) for x in v)
    return str(v)


def explain_sweep(ev: SweepEval, params: AnalysisParams) -> list[Explanation]:
    """Everything calculated for one sweep, in the order of the calculation."""
    mf, i = ev.mf, ev.index
    out: list[Explanation] = []
    rbw = setting(mf, i, "osa", "resolution", "nm")
    head = Explanation(
        "Sweep",
        steps=[
            ("file", mf.name, ""),
            ("sweep", i + 1, f"of {mf.n_sweeps}"),
            ("generator frequency f", ev.frequency_hz, "Hz"),
            ("OSA resolution RBW (metadata)", rbw if isinstance(rbw, int | float) else None, "nm"),
            (
                "RBW used",
                effective_rbw(mf, i, params),
                "nm (automatic)" if params.rbw_manual_nm is None else "nm (manual)",
            ),
        ],
    )
    if ev.error:
        head.warnings.append(f"no evaluation of the spectrum: {ev.error}")
    out.append(head)

    sp = ev.spectrum
    if sp is not None:
        out.append(Explanation.from_log("Peak wavelength", sp.peak.log, "peak"))
        out.append(
            Explanation.from_log(
                "Baseline, line width and power (spectrum evaluation)", sp.log, "spectrum"
            )
        )
    if ev.lasing is not None:
        out.append(
            Explanation(
                "Lasing classification",
                "thresholds on SNR, line width and fit",
                "no_peak if SNR < SNR_min or width < RBW/2; ase if width > ASE width; "
                "unclear if no fit; else lasing",
                {"SNR_min [dB]": params.snr_min_db, "ASE width [nm]": params.ase_min_nm},
                [
                    ("SNR", ev.lasing.snr_db, "dB"),
                    ("status", ev.lasing.status, ""),
                    ("reason", ev.lasing.reason or "–", ""),
                ],
                doc="series",
            )
        )
    for title, res in (("Electrical pulse (scope)", ev.electrical), ("Optical pulse", ev.optical)):
        if res is not None:
            out.append(Explanation.from_log(title, res.log, "pulse"))
    if ev.i_max_a is not None:
        out.append(
            Explanation(
                "Pulse current",
                "voltage of the electrical pulse divided by the resistor",
                "I_max = U_max / R (voltage drop across the load not subtracted)",
                {"R [Ω]": params.resistor_ohm},
                [("I_max", ev.i_max_a * 1e3, "mA")],
                doc="pulse",
            )
        )
    res_ex = _explain_length(ev, params)
    if res_ex is not None:
        out.append(res_ex)
    if sp is not None and ev.frequency_hz:
        out.append(_explain_power(ev, params))
    if ev.warnings:
        out.append(Explanation("Further notes", warnings=list(ev.warnings)))
    return out


def _explain_length(ev: SweepEval, p: AnalysisParams) -> Explanation | None:
    if ev.frequency_hz is None:
        return None
    k = path_factor(p.resonator_type)
    ex = Explanation(
        "Harmonic, fundamental frequency and fiber length",
        "allowed harmonic n closest to f / f₀,ref (logarithmic distance)",
        "f₀ = f / n;  L = c₀ / (k · n_g · f₀)",
        {
            "harmonic from": p.f0_mode,
            "allowed harmonics": p.allowed_harmonics,
            "group index n_g": p.group_index,
            "resonator type": f"{p.resonator_type} (k = {k:g})",
            "c₀ [m/s]": C0,
        },
        doc="resonator",
    )
    ex.steps.append(("generator frequency f", ev.frequency_hz, "Hz"))
    h = ev.harmonic
    if h is not None:
        ex.steps += [
            ("f / f₀,ref", h.n_continuous, ""),
            ("chosen harmonic n", h.n, ""),
            ("deviation f₀ / f₀,ref − 1", h.deviation * 100, "%"),
            ("tolerance", h.tolerance * 100, "%"),
        ]
        if not h.ok:
            ex.warnings.append("the deviation is larger than the tolerance: harmonic unclear")
    elif p.f0_mode == "none":
        ex.steps.append(("harmonic n", 1, "(generator frequency = fundamental)"))
    else:
        ex.warnings.append(
            "no expected fundamental frequency (fiber length or reference missing): n = 1 used"
        )
    ex.steps += [("fundamental frequency f₀", ev.f0_hz, "Hz"), ("fiber length L", ev.length_m, "m")]
    return ex


def _explain_power(ev: SweepEval, p: AnalysisParams) -> Explanation:
    sp = ev.spectrum
    assert sp is not None
    shape = p.pulse_shape
    k_shape = SHAPE_FACTORS.get(shape)
    formula = "E = P_avg / f_rep;  " + (
        "P_peak = E / τ_eff" if shape == "measured" else "P_peak = E / (k · τ_FWHM)"
    )
    ex = Explanation(
        "Pulse energy and peak power",
        "all average power is assumed to be in the pulses; f_rep = generator frequency",
        formula,
        {"pulse shape": shape, "shape factor k": k_shape},
        doc="pulse",
    )
    ex.steps += [
        ("f_rep", ev.frequency_hz, "Hz"),
        ("pulse duration τ", None if ev.tau_s is None else ev.tau_s * 1e9, "ns"),
        ("τ taken from", ev.tau_source or "–", ""),
        ("P_avg = P_FWHM (power in the width window)", sp.p_window_mw, "mW"),
        ("E from P_FWHM", None if ev.energy_j is None else ev.energy_j * 1e9, "nJ"),
        ("P_peak from P_FWHM", ev.peak_power_w, "W"),
        ("P_avg = P_line (line without ASE)", sp.p_line_mw, "mW"),
        ("E from P_line", None if ev.energy_line_j is None else ev.energy_line_j * 1e9, "nJ"),
        ("P_peak from P_line", ev.peak_power_line_w, "W"),
    ]
    if ev.tau_s is None:
        ex.warnings.append("no pulse duration (scope trace or generator pulse width): no P_peak")
    return ex


def _slug(text: str) -> str:
    out = "".join(c for c in text.lower() if c.isalnum() or c in " -")
    return out.strip().replace(" ", "-")


def to_html(sections: Sequence[Explanation], links: bool = True) -> str:
    """Explanation as HTML (for a QTextBrowser)."""
    parts: list[str] = []
    for s in sections:
        parts.append(f"<h3>{html.escape(s.title)}</h3>")
        if s.method:
            parts.append(f"<p><b>Method:</b> {html.escape(s.method)}</p>")
        if s.formula:
            parts.append(f"<p><b>Formula:</b> <code>{html.escape(s.formula)}</code></p>")
        rows = [(k, _num(v), "", "param") for k, v in s.params.items()]
        rows += [(n, _num(v), u, "step") for n, v, u in s.steps]
        if rows:
            parts.append("<table cellspacing='0' cellpadding='2'>")
            for name, value, unit, kind in rows:
                style = " style='color:gray'" if kind == "param" else ""
                parts.append(
                    f"<tr{style}><td>{html.escape(str(name))}</td><td>&nbsp;=&nbsp;</td>"
                    f"<td align='right'>{html.escape(value)}</td>"
                    f"<td>&nbsp;{html.escape(unit)}</td></tr>"
                )
            parts.append("</table>")
        for w in s.warnings:
            parts.append(f"<p style='color:#c06000'>⚠ {html.escape(w)}</p>")
        if links and s.doc in DOC_CHAPTERS:
            chapter = DOC_CHAPTERS[s.doc]
            parts.append(
                f"<p><a href='help:calculations.md#{_slug(chapter)}'>"
                f"→ Calculations, {html.escape(chapter)}</a></p>"
            )
    return "".join(parts)


def to_text(sections: Sequence[Explanation]) -> str:
    """Explanation as plain text (for the clipboard)."""
    lines: list[str] = []
    for s in sections:
        lines.append(s.title)
        if s.method:
            lines.append(f"  Method: {s.method}")
        if s.formula:
            lines.append(f"  Formula: {s.formula}")
        lines += [f"  {k} = {_num(v)}" for k, v in s.params.items()]
        lines += [f"  {n} = {_num(v)} {u}".rstrip() for n, v, u in s.steps]
        lines += [f"  warning: {w}" for w in s.warnings]
        if s.doc in DOC_CHAPTERS:
            lines.append(f"  see docs/calculations.md, {DOC_CHAPTERS[s.doc]}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def sweep_title(ev: SweepEval) -> str:
    """Label of a sweep for the selection box of the dialog."""
    return sweep_label(ev.mf, ev.index)
