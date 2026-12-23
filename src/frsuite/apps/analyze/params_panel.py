"""Panel with all analysis parameters (peak, line width, baseline, RBW, resonator, pulse).

Every change is applied immediately to all analysis views and stored in ``analysis.json``
in the configuration folder. "Defaults" restores the values of the previous viewer.
"""

from __future__ import annotations

import contextlib
from pathlib import Path

from PySide6.QtCore import Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from frsuite.analysis.lineshape import level_fraction
from frsuite.apps.analyze.compute import AnalysisParams
from frsuite.gui_common.tooltips import label_tips, set_tip

__all__ = ["ParamsPanel"]


def _combo(items: list[tuple[str, str]]) -> QComboBox:
    c = QComboBox()
    for value, text in items:
        c.addItem(text, value)
    return c


def _spin(lo: float, hi: float, decimals: int, step: float, suffix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(lo, hi)
    s.setDecimals(decimals)
    s.setSingleStep(step)
    if suffix:
        s.setSuffix(" " + suffix)
    s.setKeyboardTracking(False)
    return s


def _set_combo(c: QComboBox, value: object) -> None:
    i = c.findData(value)
    c.setCurrentIndex(max(0, i))


class ParamsPanel(QScrollArea):
    """Editable :class:`AnalysisParams`; emits :attr:`changed` after every edit."""

    changed = Signal(object)

    def __init__(self, path: Path | None = None, parent: QWidget | None = None) -> None:
        """Create the panel (parameters loaded from ``path`` if given)."""
        super().__init__(parent)
        self.setObjectName("AnalysisParams")
        self.path = path
        self.params = AnalysisParams.load(path) if path is not None else AnalysisParams()
        self._updating = False

        # peak and width
        self.peak_method = _combo(
            [
                ("gaussian", "Gaussian fit"),
                ("lorentzian", "Lorentzian fit"),
                ("centroid", "Centroid"),
                ("raw", "Raw maximum"),
            ]
        )
        self.limit = _spin(-200, 0, 1, 1, "dBm")
        self.width_level = QComboBox()
        self.width_level.setEditable(True)
        for value, text in (("fwhm", "fwhm"), ("10db", "10db"), ("1/e2", "1/e2")):
            self.width_level.addItem(text, value)
        self.width_method = _combo(
            [
                ("data", "Data points (interpolated)"),
                ("gaussian", "Gaussian fit"),
                ("lorentzian", "Lorentzian fit"),
                ("sech2", "sech² fit"),
            ]
        )
        g_peak = QGroupBox("Peak and line width")
        f = QFormLayout(g_peak)
        f.addRow("Peak wavelength from:", self.peak_method)
        f.addRow("Detection limit:", self.limit)
        f.addRow("Width at level:", self.width_level)
        f.addRow("Width from:", self.width_method)

        # baseline
        self.base_mode = _combo(
            [("edges", "Edges of the span"), ("local", "Local (fit zone)"), ("none", "None")]
        )
        self.base_order = QSpinBox()
        self.base_order.setRange(0, 2)
        self.fwhm_est = _spin(0.001, 50, 3, 0.01, "nm")
        self.k_excl = _spin(0.5, 100, 1, 0.5, "×")
        self.excl_fixed = QCheckBox("fixed half width")
        self.excl_hw = _spin(0.001, 50, 3, 0.01, "nm")
        self.excl_drawn = QLineEdit()
        self.excl_drawn.setReadOnly(True)
        self.excl_drawn.setPlaceholderText("not drawn (draw it in 'Peak / line width')")
        self.excl_clear = QPushButton("Clear")
        self.k_fit = _spin(1, 200, 1, 1, "×")
        g_base = QGroupBox("ASE baseline and exclusion zone")
        f = QFormLayout(g_base)
        f.addRow("Baseline:", self.base_mode)
        f.addRow("Polynomial order:", self.base_order)
        f.addRow("Estimated width:", self.fwhm_est)
        f.addRow("Exclusion zone:", self.k_excl)
        row = QHBoxLayout()
        row.addWidget(self.excl_fixed)
        row.addWidget(self.excl_hw)
        f.addRow("", row)
        row = QHBoxLayout()
        row.addWidget(self.excl_drawn, 1)
        row.addWidget(self.excl_clear)
        f.addRow("Drawn zone:", row)
        f.addRow("Fit zone (local):", self.k_fit)

        # RBW and lasing
        self.deconv = QCheckBox("Deconvolve the OSA resolution (√(w² − RBW²))")
        self.oversampling = QCheckBox("Correct powers by Δλ/RBW")
        self.rbw_mode = _combo([("auto", "Auto (from the file)"), ("manual", "Manual")])
        self.rbw = _spin(0.001, 10, 3, 0.01, "nm")
        self.points_mode = _combo([("auto", "Auto (from the file)"), ("manual", "Manual")])
        self.points = QSpinBox()
        self.points.setRange(2, 1_000_000)
        self.points.setKeyboardTracking(False)
        self.rbw.setValue(0.03)
        self.points.setValue(1001)
        self.dl_info = QLabel()
        self.dl_info.setWordWrap(True)
        self._auto: tuple[float | None, int | None, float | None] = (None, None, None)
        self.snr_min = _spin(0, 100, 1, 1, "dB")
        self.ase_min = _spin(0.01, 100, 2, 0.1, "nm")
        g_rbw = QGroupBox("Resolution (RBW) and lasing")
        f = QFormLayout(g_rbw)
        f.addRow(self.deconv)
        f.addRow(self.oversampling)
        for label, mode, field in (
            ("RBW:", self.rbw_mode, self.rbw),
            ("Points:", self.points_mode, self.points),
        ):
            row = QHBoxLayout()
            row.addWidget(mode, 1)
            row.addWidget(field, 1)
            f.addRow(label, row)
        f.addRow("", self.dl_info)
        f.addRow("Lasing from SNR:", self.snr_min)
        f.addRow("ASE above width:", self.ase_min)

        # resonator
        self.n_g = _spin(1.0, 2.0, 4, 0.001)
        self.res_type = _combo(
            [
                ("linear", "Linear (round trip, k = 2)"),
                ("ring", "Ring (k = 1)"),
                ("single_pass", "Single pass (k = 1)"),
            ]
        )
        self.ref_wl = _spin(400, 2500, 2, 1, "nm")
        self.disp = _spin(-500, 500, 2, 0.5, "ps/(nm·km)")
        self.harmonics = QLineEdit()
        self.f0_mode = _combo(
            [
                ("length", "Fiber length in the metadata"),
                ("reference", "Reference f0 below"),
                ("none", "None (f = fundamental)"),
            ]
        )
        self.f0_ref = _spin(0, 1e9, 3, 1, "Hz")
        g_res = QGroupBox("Resonator and length")
        f = QFormLayout(g_res)
        f.addRow("Group index n_g:", self.n_g)
        f.addRow("Resonator:", self.res_type)
        f.addRow("n_g valid at:", self.ref_wl)
        f.addRow("Dispersion D:", self.disp)
        f.addRow("Allowed harmonics:", self.harmonics)
        f.addRow("Harmonic from:", self.f0_mode)
        f.addRow("Reference f0:", self.f0_ref)

        # pulse
        self.pulse_low = _combo(
            [("min", "Max/min of the trace"), ("baseline", "Max/baseline (median outside)")]
        )
        self.pulse_shape = _combo(
            [
                ("rect", "Rectangle"),
                ("gaussian", "Gaussian"),
                ("sech2", "sech²"),
                ("measured", "Measured (τ_eff from the scope)"),
            ]
        )
        self.resistor = _spin(0.001, 1e6, 3, 1, "Ω")
        g_pulse = QGroupBox("Pulse and peak power")
        f = QFormLayout(g_pulse)
        f.addRow("Pulse FWHM between:", self.pulse_low)
        f.addRow("Pulse shape:", self.pulse_shape)
        f.addRow("Current resistor:", self.resistor)

        # FBG finder
        self.fbg_kind = _combo(
            [("peaks", "Peaks (reflection, lasing)"), ("dips", "Dips (transmission)")]
        )
        self.fbg_height = _spin(1, 80, 1, 1, "dB")
        self.fbg_sep = _spin(0.01, 50, 2, 0.1, "nm")
        self.fbg_width = _spin(0.01, 50, 2, 0.1, "nm")
        g_fbg = QGroupBox("FBG finder")
        f = QFormLayout(g_fbg)
        f.addRow("Gratings are:", self.fbg_kind)
        f.addRow("Minimum height:", self.fbg_height)
        f.addRow("Separation:", self.fbg_sep)
        f.addRow("Maximum width:", self.fbg_width)

        defaults = QPushButton("Defaults")
        defaults.clicked.connect(self.reset)
        for w, key in (
            (self.peak_method, "peak_method"),
            (self.limit, "limit"),
            (self.width_level, "width_level"),
            (self.width_method, "width_method"),
            (self.base_mode, "base_mode"),
            (self.base_order, "base_order"),
            (self.fwhm_est, "fwhm_est"),
            (self.k_excl, "k_excl"),
            (self.excl_fixed, "excl_fixed"),
            (self.excl_hw, "excl_hw"),
            (self.excl_drawn, "excl_drawn"),
            (self.excl_clear, "excl_clear"),
            (self.k_fit, "k_fit"),
            (self.deconv, "deconv"),
            (self.oversampling, "oversampling"),
            (self.rbw_mode, "rbw_mode"),
            (self.rbw, "rbw"),
            (self.points_mode, "points_mode"),
            (self.points, "points"),
            (self.fbg_kind, "fbg_kind"),
            (self.fbg_height, "fbg_height"),
            (self.fbg_sep, "fbg_sep"),
            (self.fbg_width, "fbg_width"),
            (self.snr_min, "snr_min"),
            (self.ase_min, "ase_min"),
            (self.n_g, "n_g"),
            (self.res_type, "res_type"),
            (self.ref_wl, "ref_wl"),
            (self.disp, "disp"),
            (self.harmonics, "harmonics"),
            (self.f0_mode, "f0_mode"),
            (self.f0_ref, "f0_ref"),
            (self.pulse_low, "pulse_low"),
            (self.pulse_shape, "pulse_shape"),
            (self.resistor, "resistor"),
            (defaults, "defaults"),
        ):
            set_tip(w, f"params.{key}")
        for g in (g_peak, g_base, g_rbw, g_res, g_pulse, g_fbg):
            layout = g.layout()
            if isinstance(layout, QFormLayout):
                label_tips(layout)

        body = QWidget()
        lay = QVBoxLayout(body)
        for g in (g_peak, g_base, g_rbw, g_res, g_pulse, g_fbg):
            lay.addWidget(g)
        lay.addWidget(defaults)
        lay.addStretch(1)
        self.setWidget(body)
        self.setWidgetResizable(True)

        self._show(self.params)
        for c in (
            self.peak_method,
            self.width_method,
            self.base_mode,
            self.res_type,
            self.f0_mode,
            self.pulse_low,
            self.pulse_shape,
            self.rbw_mode,
            self.points_mode,
            self.fbg_kind,
        ):
            c.currentIndexChanged.connect(self._edited)
        edit = self.width_level.lineEdit()
        if edit is not None:
            edit.editingFinished.connect(self._edited)
        self.width_level.activated.connect(self._edited)
        for s in (
            self.limit,
            self.fwhm_est,
            self.k_excl,
            self.excl_hw,
            self.k_fit,
            self.snr_min,
            self.ase_min,
            self.n_g,
            self.ref_wl,
            self.disp,
            self.f0_ref,
            self.resistor,
            self.rbw,
            self.points,
            self.fbg_height,
            self.fbg_sep,
            self.fbg_width,
        ):
            s.valueChanged.connect(self._edited)
        self.base_order.valueChanged.connect(self._edited)
        for b in (self.excl_fixed, self.deconv, self.oversampling):
            b.toggled.connect(self._edited)
        self.harmonics.editingFinished.connect(self._edited)
        self.excl_clear.clicked.connect(lambda: self.set_exclusion_range(None))

    # ------------------------------------------------------------------ values
    def _show(self, p: AnalysisParams) -> None:
        self._updating = True
        try:
            _set_combo(self.peak_method, p.peak_method)
            self.limit.setValue(p.detection_limit_dbm)
            self.width_level.setEditText(p.width_level)
            _set_combo(self.width_method, p.width_method)
            _set_combo(self.base_mode, p.baseline_mode)
            self.base_order.setValue(p.baseline_order)
            self.fwhm_est.setValue(p.fwhm_estimate_nm)
            self.k_excl.setValue(p.k_exclude)
            self.excl_fixed.setChecked(p.exclude_halfwidth_nm is not None)
            self.excl_hw.setValue(p.exclude_halfwidth_nm or 0.3)
            self.excl_hw.setEnabled(p.exclude_halfwidth_nm is not None)
            self.excl_drawn.setText(
                ""
                if p.exclude_range_nm is None
                else f"{p.exclude_range_nm[0]:.4f} … {p.exclude_range_nm[1]:.4f} nm"
            )
            self.k_fit.setValue(p.k_fit)
            self.deconv.setChecked(p.deconvolve_rbw)
            self.oversampling.setChecked(p.apply_oversampling)
            _set_combo(self.rbw_mode, "auto" if p.rbw_manual_nm is None else "manual")
            _set_combo(self.points_mode, "auto" if p.points_manual is None else "manual")
            self._show_dl(p)
            _set_combo(self.fbg_kind, p.fbg_kind)
            self.fbg_height.setValue(p.fbg_min_height_db)
            self.fbg_sep.setValue(p.fbg_separation_nm)
            self.fbg_width.setValue(p.fbg_max_width_nm)
            self.snr_min.setValue(p.snr_min_db)
            self.ase_min.setValue(p.ase_min_nm)
            self.n_g.setValue(p.group_index)
            _set_combo(self.res_type, p.resonator_type)
            self.ref_wl.setValue(p.reference_wavelength_nm)
            self.disp.setValue(p.dispersion_ps_nm_km)
            self.harmonics.setText(", ".join(str(h) for h in p.allowed_harmonics))
            _set_combo(self.f0_mode, p.f0_mode)
            self.f0_ref.setValue(p.f0_reference_hz or 0.0)
            self.f0_ref.setEnabled(p.f0_mode == "reference")
            _set_combo(self.pulse_low, p.pulse_low)
            _set_combo(self.pulse_shape, p.pulse_shape)
            self.resistor.setValue(p.resistor_ohm)
        finally:
            self._updating = False

    def _read(self) -> AnalysisParams:
        p = AnalysisParams()
        p.peak_method = str(self.peak_method.currentData())
        p.detection_limit_dbm = self.limit.value()
        level = self.width_level.currentText().strip().lower().replace(" ", "") or "fwhm"
        try:
            level_fraction(level)
        except ValueError:
            level = self.params.width_level
            self.width_level.setEditText(level)
        p.width_level = level
        p.width_method = str(self.width_method.currentData())
        p.baseline_mode = str(self.base_mode.currentData())
        p.baseline_order = self.base_order.value()
        p.fwhm_estimate_nm = self.fwhm_est.value()
        p.k_exclude = self.k_excl.value()
        p.exclude_halfwidth_nm = self.excl_hw.value() if self.excl_fixed.isChecked() else None
        p.exclude_range_nm = self.params.exclude_range_nm
        p.k_fit = self.k_fit.value()
        p.deconvolve_rbw = self.deconv.isChecked()
        p.apply_oversampling = self.oversampling.isChecked()
        # switching to manual starts with the value shown so far (the one from the file)
        if self.rbw_mode.currentData() == "manual":
            p.rbw_manual_nm = self.rbw.value()
        if self.points_mode.currentData() == "manual":
            p.points_manual = self.points.value()
        p.fbg_kind = str(self.fbg_kind.currentData())
        p.fbg_min_height_db = self.fbg_height.value()
        p.fbg_separation_nm = self.fbg_sep.value()
        p.fbg_max_width_nm = self.fbg_width.value()
        p.snr_min_db = self.snr_min.value()
        p.ase_min_nm = self.ase_min.value()
        p.group_index = self.n_g.value()
        p.resonator_type = str(self.res_type.currentData())
        p.reference_wavelength_nm = self.ref_wl.value()
        p.dispersion_ps_nm_km = self.disp.value()
        try:
            harm = tuple(
                sorted({int(x) for x in self.harmonics.text().replace(";", ",").split(",") if x})
            )
        except ValueError:
            harm = ()
        p.allowed_harmonics = tuple(h for h in harm if h > 0) or self.params.allowed_harmonics
        p.f0_mode = str(self.f0_mode.currentData())
        p.f0_reference_hz = self.f0_ref.value() or None
        p.pulse_low = str(self.pulse_low.currentData())
        p.pulse_shape = str(self.pulse_shape.currentData())
        p.resistor_ohm = self.resistor.value()
        return p

    def show_file_values(
        self, rbw_nm: float | None, points: int | None, span_nm: float | None
    ) -> None:
        """RBW, points and span of the selected sweep (what *Auto* uses)."""
        self._auto = (rbw_nm, points, span_nm)
        self._updating = True
        try:
            self._show_dl(self.params)
        finally:
            self._updating = False

    def _show_dl(self, p: AnalysisParams) -> None:
        """Fields and info line for RBW, points and Δλ."""
        rbw, points, span = self._auto
        self.rbw.setEnabled(p.rbw_manual_nm is not None)
        self.points.setEnabled(p.points_manual is not None)
        used_rbw = p.rbw_manual_nm if p.rbw_manual_nm is not None else rbw
        used_points = p.points_manual if p.points_manual is not None else points
        if used_rbw is not None:
            self.rbw.setValue(used_rbw)
        if used_points is not None:
            self.points.setValue(used_points)
        lines = []
        if points is None:
            lines.append("Select a sweep to see the values of its file.")
        else:
            lines.append(
                f"File: RBW {f'{rbw:g} nm' if rbw is not None else 'not stored'}, {points} points"
            )
        if span is not None and used_points is not None and used_points > 1:
            step = span / (used_points - 1)
            text = f"Δλ = {step * 1e3:.4g} pm"
            if used_rbw:
                text += f", Δλ/RBW = {step / used_rbw:.3g}"
                if step >= used_rbw:
                    text += " (no correction needed)"
            lines.append(text)
        self.dl_info.setText("<br>".join(lines))

    def _edited(self) -> None:
        if self._updating:
            return
        self.set_params(self._read())

    def set_params(self, p: AnalysisParams) -> None:
        """Show and apply new parameters (stored and announced if they changed)."""
        changed = p.key() != self.params.key()
        self.params = p
        self._show(p)
        if not changed:
            return
        if self.path is not None:
            with contextlib.suppress(OSError):
                p.save(self.path)
        self.changed.emit(p)

    def set_exclusion_range(self, rng: tuple[float, float] | None) -> None:
        """Exclusion zone drawn with the mouse (``None`` = back to automatic)."""
        p = AnalysisParams.from_dict(self.params.to_dict())
        p.exclude_range_nm = None if rng is None else (min(rng), max(rng))
        self.set_params(p)

    def reset(self) -> None:
        """Back to the defaults."""
        self.set_params(AnalysisParams())
