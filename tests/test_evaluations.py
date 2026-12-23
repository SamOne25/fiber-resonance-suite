"""Known-result tests for resonator, frequency scan, classification and series evaluations."""

from __future__ import annotations

import numpy as np
import pytest

from frsuite.analysis.classify import LasingThresholds, classify_lasing, find_all_peaks
from frsuite.analysis.freqscan import (
    assign_gratings,
    crosstalk,
    detect_gratings,
    heatmap,
    length_map,
    prepare_frequency_scan,
)
from frsuite.analysis.peak import PeakResult
from frsuite.analysis.resonator import (
    C0,
    ResonatorSettings,
    dispersion_delay_s,
    estimate_harmonic,
    frequency_from_length,
    length_from_frequency,
    path_factor,
)
from frsuite.analysis.series import fit_trend, group_hop_sweeps

# --------------------------------------------------------------------------- resonator


def test_length_frequency_known_values() -> None:
    # 50 km linear resonator, n_g = 1.468: f0 = c / (2 · 1.468 · 50000) = 2042.18 Hz
    f0 = float(frequency_from_length(50_000.0, 1.468, "linear"))
    assert f0 == pytest.approx(C0 / (2 * 1.468 * 50_000.0))
    assert f0 == pytest.approx(2042.18, abs=0.01)
    assert float(length_from_frequency(f0, 1.468, "linear")) == pytest.approx(50_000.0)
    assert float(length_from_frequency(f0, 1.468, "ring")) == pytest.approx(100_000.0)
    assert path_factor("single_pass") == 1.0
    with pytest.raises(ValueError, match="resonator type"):
        path_factor("spiral")


def test_group_index_difference_of_old_programs() -> None:
    # 1.462 (AIO Control) vs 1.468 (viewer) at 2000.4 Hz: ≈ 209 m
    d = float(length_from_frequency(2000.4, 1.462) - length_from_frequency(2000.4, 1.468))
    assert d == pytest.approx(209.5, abs=1.0)


def test_dispersion_delay() -> None:
    st = ResonatorSettings(dispersion_ps_nm_km=17.0, reference_wavelength_nm=1550.0)
    # 17 ps/(nm km) · (2 · 50 km) · 10 nm = 17 000 ps = 17 ns
    assert float(dispersion_delay_s(50_000.0, 1560.0, st)) == pytest.approx(17e-9)
    assert float(dispersion_delay_s(50_000.0, 1550.0, st)) == 0.0
    ring = ResonatorSettings(resonator_type="ring")
    assert float(dispersion_delay_s(50_000.0, 1560.0, ring)) == pytest.approx(8.5e-9)


def test_harmonic_estimate() -> None:
    h = estimate_harmonic(200_040.2, 2000.4, tolerance=0.002)
    assert h.n == 100
    assert h.ok
    assert h.f0_hz == pytest.approx(2000.402)
    odd = estimate_harmonic(202_040.4, 2000.4, tolerance=0.002)  # 101 · f0
    assert odd.n == 100
    assert not odd.ok
    assert odd.n_integer == 101
    with pytest.raises(ValueError, match="positive"):
        estimate_harmonic(0.0, 2000.4)


# --------------------------------------------------------------------------- frequency scan
LAMBDAS = [1545.0, 1550.0, 1555.0]


def scan_spectra(freqs: np.ndarray) -> np.ndarray:
    """Each grating resonates at its own frequency; spectrum shows a line there."""
    wl = np.linspace(1539.0, 1561.0, 1001)
    out = np.empty((freqs.size, wl.size, 3))
    for i, f in enumerate(freqs):
        mw = np.full(wl.size, 1e-9)
        for g, lam in enumerate(LAMBDAS):
            res = 1.0 / (1.0 + ((f - (2042.0 + 0.5 * g)) / 0.05) ** 2)
            mw += 1e-6 * res * np.exp(-((wl - lam) ** 2) / (2 * 0.05**2))
        out[i, :, 0], out[i, :, 1], out[i, :, 2] = wl, 10 * np.log10(mw), mw
    return out


def test_frequency_scan_pipeline() -> None:
    freqs = np.round(np.arange(2041.5, 2043.5, 0.05), 6)
    spectra = scan_spectra(freqs)
    f_list: list[float | None] = list(freqs[::-1])  # unsorted input
    f_list.append(None)
    spectra = np.concatenate([spectra[::-1], spectra[:1]])
    data = prepare_frequency_scan(f_list, spectra, "raw")
    assert data.n == freqs.size
    assert data.n_invalid == 1
    assert np.all(np.diff(data.f_hz) > 0)

    centres = detect_gratings(data.peak_nm, data.peak_dbm, LAMBDAS, window_nm=0.3)
    assert [round(c, 1) for c, _ in centres] == LAMBDAS
    assert data.f_hz[centres[1][1]] == pytest.approx(2042.5)
    groups = assign_gratings(data.peak_nm, centres, 0.3)
    assert set(groups.tolist()) <= {-1, 0, 1, 2}
    hidden = detect_gratings(data.peak_nm, data.peak_dbm, LAMBDAS, 0.3, hidden=[1550.0])
    assert len(hidden) == 2

    st = ResonatorSettings(reference_wavelength_nm=1550.0)
    lm = length_map(data, st, divider=1.0, reference_index=centres[1][1])
    k = centres[1][1]
    assert lm.length_m[k] == pytest.approx(float(length_from_frequency(2042.5)))
    assert lm.delta_length_m[k] == pytest.approx(0.0, abs=1e-6)  # reference grating at λ_ref
    k0 = centres[0][1]  # 1545 nm: Δt = 17·2·L·(−5 nm) < 0 → corrected length longer
    assert lm.dispersion_delay_s[k0] < 0
    assert lm.length_corrected_m[k0] > lm.length_m[k0]

    x, y = heatmap(spectra[data.sweep_index], lm, st, corrected=False)
    assert x.shape == y.shape == (data.n, 1001)
    assert np.allclose(y[:, 0], lm.length_m)
    _, yc = heatmap(spectra[data.sweep_index], lm, st, corrected=True)
    assert not np.allclose(yc, y)

    xt = crosstalk(spectra[data.sweep_index], centres, 0.3)
    assert len(xt) == 3
    cell = xt[1].cells[centres[0][0]]
    assert cell.db < -10  # neighbour off resonance is much weaker
    assert np.isfinite(xt[1].floor_dbm)


def test_old_viewer_window_inconsistency_fixed() -> None:
    peak_nm = np.array([1550.0, 1550.2, 1550.12])
    centres = [(1550.0, 0)]
    # within ±Δλ (old colouring) but outside ±Δλ/2: no longer assigned
    assert assign_gratings(peak_nm, centres, 0.3).tolist() == [0, -1, 0]


# --------------------------------------------------------------------------- classification


def peak(snr: float, fwhm: float | None, fallback: bool = False) -> PeakResult:
    return PeakResult(1550.0, -40.0, "gaussian", 0, None, fwhm, 1e-7, snr, 10, fallback)


def test_lasing_classification() -> None:
    assert classify_lasing(peak(15.0, 0.05), 0.03).status == "lasing"
    assert classify_lasing(peak(3.0, 0.05), 0.03).status == "no_peak"
    assert classify_lasing(peak(15.0, 2.0), 0.03).status == "ase"
    assert classify_lasing(peak(15.0, 0.005), 0.03).status == "no_peak"
    assert classify_lasing(peak(15.0, None, fallback=True), 0.03).status == "unclear"
    strict = LasingThresholds(snr_min_db=20.0)
    assert classify_lasing(peak(15.0, 0.05), 0.03, strict).status == "no_peak"


def test_find_all_peaks() -> None:
    wl = np.linspace(1549.0, 1551.0, 1001)
    mw = (
        1e-9
        + 1e-6 * np.exp(-((wl - 1549.5) ** 2) / 2e-4)
        + 5e-7 * np.exp(-((wl - 1550.5) ** 2) / 2e-4)
    )
    p = 10 * np.log10(mw)
    p[:10] = -120.0
    found = find_all_peaks(wl, p, min_level_dbm=-70.0, min_distance_nm=0.1)
    assert [round(x, 2) for x, _ in found] == [1549.5, 1550.5]
    assert found[0][1] == pytest.approx(-60.0, abs=0.1)


# --------------------------------------------------------------------------- series


def test_hop_grouping_by_frequency_and_order() -> None:
    plan = [200045.48, 200040.2, 2000.4]
    sweeps = [200045.48, 200040.2, 200045.48, 2000.4, None, 999.0]
    g = group_hop_sweeps(sweeps, plan, sequence=[0, 1, 0, 2])
    assert g.group == [0, 1, 0, 2, 0, -1]  # sweep 4 has no frequency: position → A
    assert g.by_position == [False, False, False, False, True, False]
    assert g.round_index == [0, 0, 0, 0, 1, 1]
    assert g.members(0) == [0, 2, 4]
    assert len(g.warnings) == 2
    with pytest.raises(ValueError, match="sequence"):
        group_hop_sweeps([1.0], [1.0], sequence=[3])


def test_linear_threshold_fit() -> None:
    x = np.array([10.0, 12.0, 14.0, 16.0, 18.0, 20.0])
    y = 3.0 * (x - 11.0)  # threshold at 11 V
    fit = fit_trend(x, y, "linear")
    assert fit.threshold == pytest.approx(11.0)
    assert fit.slope == pytest.approx(3.0)
    assert fit.r_squared == pytest.approx(1.0)
    rng = np.random.default_rng(1)
    noisy = fit_trend(x, y + rng.normal(0, 0.3, x.size), "linear", x_range=(12.0, None))
    assert noisy.n_points == 5
    assert noisy.threshold == pytest.approx(11.0, abs=3 * noisy.threshold_err)


def test_origin_and_power_fits() -> None:
    x = np.array([1.0, 2.0, 3.0, 4.0])
    assert fit_trend(x, 2.5 * x, "origin").slope == pytest.approx(2.5)
    p = fit_trend(x, 4.0 * x**1.5, "power")
    assert p.exponent == pytest.approx(1.5)
    assert p.slope == pytest.approx(4.0)
    with pytest.raises(ValueError, match="equal"):
        fit_trend([1.0, 1.0], [1.0, 2.0])
    with pytest.raises(ValueError, match="Unknown"):
        fit_trend(x, x, "cubic")
