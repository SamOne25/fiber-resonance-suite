"""Known-result tests for line shapes, line width, baseline, powers and pulses."""

from __future__ import annotations

import math

import numpy as np
import pytest

from frsuite.analysis.lineshape import fit_shape, level_fraction, shape_profile, shape_width
from frsuite.analysis.peak import find_peak
from frsuite.analysis.pulse import (
    SHAPE_FACTORS,
    analyze_pulse,
    current_from_voltage,
    peak_power_w,
    pulse_delay_s,
    pulse_energy_j,
)
from frsuite.analysis.spectrum import (
    BaselineSettings,
    SpectrumSettings,
    analyze_spectrum,
    oversampling_factor,
)

X0 = 1550.0
WL = np.linspace(1549.0, 1551.0, 1001)  # 2 pm spacing


def spectrum_dbm(
    shape: str = "gaussian",
    fwhm: float = 0.08,
    amp: float = 1e-3,
    ase: float = 1e-6,
    slope: float = 0.0,
):
    scale = fwhm / shape_width(shape, 1.0, 0.5)
    mw = ase + slope * (WL - X0) + shape_profile(shape, WL, amp, X0, scale)
    return 10 * np.log10(mw)


@pytest.mark.parametrize(
    ("level", "fraction"),
    [
        ("fwhm", 0.5),
        ("50%", 0.5),
        ("-3dB", 10**-0.3),
        ("-10 dB", 0.1),
        ("10dB", 0.1),
        ("1/e2", math.exp(-2)),
        (0.25, 0.25),
    ],
)
def test_level_fraction(level: str | float, fraction: float) -> None:
    assert level_fraction(level) == pytest.approx(fraction)


def test_level_fraction_errors() -> None:
    for bad in ("abc", 0.0, 1.0, "150%"):
        with pytest.raises(ValueError, match="evel"):
            level_fraction(bad)


def test_shape_widths_known_values() -> None:
    assert shape_width("gaussian", 1.0) == pytest.approx(2.354820045)
    assert shape_width("lorentzian", 1.0) == pytest.approx(2.0)
    assert shape_width("sech2", 1.0) == pytest.approx(1.762747174)
    assert shape_width("gaussian", 1.0, math.exp(-2)) == pytest.approx(4.0)  # 1/e² full width = 4σ
    assert shape_width("lorentzian", 1.0, 0.1) == pytest.approx(6.0)


@pytest.mark.parametrize("shape", ["gaussian", "lorentzian", "sech2"])
def test_fit_shape_recovers_parameters(shape: str) -> None:
    scale = 0.08 / shape_width(shape, 1.0)
    y = shape_profile(shape, WL, 2.0, X0 + 0.0031, scale)
    fit = fit_shape(WL, y, shape)
    assert fit.x0 == pytest.approx(X0 + 0.0031, abs=1e-7)
    assert fit.width() == pytest.approx(0.08, rel=1e-4)


def test_lorentzian_peak_method() -> None:
    r = find_peak(WL, spectrum_dbm("lorentzian"), "lorentzian")
    assert r.method == "lorentzian"
    assert r.wavelength_nm == pytest.approx(X0, abs=1e-5)
    # slightly narrower: the median floor contains part of the wide Lorentzian wings
    assert r.fwhm_nm == pytest.approx(0.08, rel=0.03)


@pytest.mark.parametrize("method", ["data", "gaussian"])
def test_fwhm_of_gaussian_with_ase(method: str) -> None:
    r = analyze_spectrum(
        WL, spectrum_dbm(), rbw_nm=0.03, settings=SpectrumSettings(width_method=method)
    )
    assert r.width_nm == pytest.approx(0.08, rel=2e-3)
    assert r.ase_at_peak_mw == pytest.approx(1e-6, rel=0.05)
    assert r.resolution_limited is False


def test_width_at_other_levels() -> None:
    st = SpectrumSettings(width_level="1/e2", baseline=BaselineSettings(mode="none"))
    r = analyze_spectrum(WL, spectrum_dbm(ase=1e-12), settings=st)
    sigma = 0.08 / 2.354820045
    assert r.width_nm == pytest.approx(4 * sigma, rel=5e-3)


def test_tilted_baseline_is_removed() -> None:
    r = analyze_spectrum(WL, spectrum_dbm(slope=2e-7), settings=SpectrumSettings())
    assert r.width_nm == pytest.approx(0.08, rel=3e-3)
    assert r.baseline_fit_mask.sum() == 700  # outside ±0.3 nm


def test_exclusion_zone_variants() -> None:
    p = spectrum_dbm()
    a = analyze_spectrum(
        WL, p, settings=SpectrumSettings(baseline=BaselineSettings(exclude_halfwidth_nm=0.3))
    )
    b = analyze_spectrum(
        WL,
        p,
        settings=SpectrumSettings(baseline=BaselineSettings(exclude_range_nm=(1549.7, 1550.3))),
    )
    assert a.baseline_fit_mask.sum() == b.baseline_fit_mask.sum()
    local = analyze_spectrum(
        WL, p, settings=SpectrumSettings(baseline=BaselineSettings(mode="local", k_fit=5))
    )
    assert local.baseline_fit_mask.sum() < a.baseline_fit_mask.sum()


def test_powers_with_oversampling_correction() -> None:
    # flat spectrum: every point holds 1 µW in one RBW; true total = 1 µW · span / RBW
    flat = np.full_like(WL, -30.0)
    st = SpectrumSettings(baseline=BaselineSettings(mode="none"), peak_method="raw")
    r = analyze_spectrum(WL, flat, rbw_nm=0.1, settings=st)
    assert r.oversampling_factor == pytest.approx(0.002 / 0.1)
    assert r.p_total_mw == pytest.approx(1e-3 * 1001 * 0.02)
    off = analyze_spectrum(
        WL, flat, rbw_nm=0.1, settings=SpectrumSettings(apply_oversampling=False, peak_method="raw")
    )
    assert off.p_total_mw == pytest.approx(1001e-3)
    assert any("too high" in w for w in off.log.warnings)


def test_line_power_of_gaussian() -> None:
    # Gaussian line, RBW = spacing (factor 1): Σ P_i = A·σ√(2π)/Δλ ; inside FWHM: 76.1 %
    r = analyze_spectrum(WL, spectrum_dbm(ase=1e-9), rbw_nm=0.002)
    sigma = 0.08 / 2.354820045
    expected = 1e-3 * sigma * math.sqrt(2 * math.pi) / 0.002
    assert r.p_line_mw == pytest.approx(expected, rel=0.01)
    assert r.p_window_mw / r.p_line_mw == pytest.approx(math.erf(math.sqrt(math.log(2))), abs=0.02)


def test_oversampling_factor_rules() -> None:
    assert oversampling_factor(0.002, 0.03) == (pytest.approx(0.002 / 0.03), None)
    assert oversampling_factor(0.022, 0.03)[0] == pytest.approx(0.022 / 0.03)
    assert oversampling_factor(0.05, 0.03)[0] == 1.0
    assert oversampling_factor(0.02, 0.021, threshold=1.1)[0] == 1.0
    factor, warn = oversampling_factor(0.002, None)
    assert factor == 1.0
    assert warn is not None


def test_resolution_limited_and_deconvolution() -> None:
    r = analyze_spectrum(
        WL, spectrum_dbm(fwhm=0.05), rbw_nm=0.03, settings=SpectrumSettings(deconvolve_rbw=True)
    )
    assert r.width_deconvolved_nm == pytest.approx(math.sqrt(0.05**2 - 0.03**2), rel=5e-3)
    assert r.resolution_limited is False
    narrow = analyze_spectrum(WL, spectrum_dbm(fwhm=0.03), rbw_nm=0.03)
    assert narrow.resolution_limited is True
    assert any("resolution" in w for w in narrow.log.warnings)


def test_detection_limit_excluded_from_baseline() -> None:
    p = spectrum_dbm(ase=1e-6)
    p[:200] = -120.0
    r = analyze_spectrum(WL, p)
    assert r.ase_at_peak_mw == pytest.approx(1e-6, rel=0.05)
    assert not r.baseline_fit_mask[:200].any()


def test_spectrum_errors_are_collected() -> None:
    flat = np.full_like(WL, -50.0)
    r = analyze_spectrum(WL, flat, settings=SpectrumSettings(peak_method="raw"))
    assert r.width_nm is None
    assert r.errors


# --------------------------------------------------------------------------- pulses
T = np.arange(2000) * 1e-10


def gauss_pulse(fwhm: float = 10e-9, t0: float = 100e-9, amp: float = 0.05, offset: float = 0.0016):
    sigma = fwhm / 2.354820045
    return offset + amp * np.exp(-((T - t0) ** 2) / (2 * sigma**2))


def test_pulse_fwhm_and_tau_eff() -> None:
    v = gauss_pulse()
    for low in ("min", "baseline"):
        r = analyze_pulse(T, v, low=low)
        assert r.fwhm_s == pytest.approx(10e-9, rel=1e-3)
        assert r.baseline_v == pytest.approx(0.0016, abs=1e-6)
    # τ_eff of a Gaussian = FWHM × 1.0645
    assert r.tau_eff_s == pytest.approx(10e-9 * SHAPE_FACTORS["gaussian"], rel=2e-3)


def test_pulse_delay_and_errors() -> None:
    e = analyze_pulse(T, gauss_pulse(t0=80e-9))
    o = analyze_pulse(T, gauss_pulse(t0=110e-9))
    assert pulse_delay_s(e, o) == pytest.approx(30e-9, rel=1e-3)
    with pytest.raises(ValueError, match="constant"):
        analyze_pulse(T, np.ones_like(T))
    with pytest.raises(ValueError, match="crossing"):
        analyze_pulse(T, gauss_pulse(t0=0.0))


def test_energy_and_peak_power() -> None:
    e = pulse_energy_j(1e-3, 2000.0)  # 1 µW at 2 kHz -> 0.5 nJ
    assert e == pytest.approx(5e-10)
    assert peak_power_w(e, 10e-9, "rect") == pytest.approx(0.05)
    assert peak_power_w(e, 10e-9, "gaussian") == pytest.approx(0.05 * 0.9394, rel=1e-4)
    assert peak_power_w(e, 10e-9, "sech2") == pytest.approx(0.05 * 0.8814, rel=1e-4)
    assert peak_power_w(e, 10.645e-9, "measured") == pytest.approx(5e-10 / 10.645e-9)
    with pytest.raises(ValueError, match="shape"):
        peak_power_w(e, 1e-9, "triangle")
    with pytest.raises(ValueError, match="positive"):
        pulse_energy_j(1.0, 0.0)


def test_measured_shape_matches_gaussian_factor() -> None:
    r = analyze_pulse(T, gauss_pulse())
    e = 1e-9
    assert peak_power_w(e, r.tau_eff_s, "measured") == pytest.approx(
        peak_power_w(e, r.fwhm_s, "gaussian"), rel=3e-3
    )


def test_current_from_voltage() -> None:
    assert current_from_voltage([2.2], 22.0)[0] == pytest.approx(0.1)
