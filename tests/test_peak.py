"""Known-result tests for the peak methods."""

from __future__ import annotations

import numpy as np
import pytest

from frsuite.analysis.peak import (
    find_peak,
    noise_floor_mw,
    peak_centroid,
    peak_gaussian,
    peak_raw,
    valid_mask,
)

X0 = 1550.0123


def gauss_dbm(
    points: int = 1001, span: float = 2.0, fwhm: float = 0.08, noise: float = 0.0, seed: int = 0
):
    wl = np.linspace(1549.0, 1549.0 + span, points)
    sigma = fwhm / 2.3548200450309493
    mw = 1e-6 + 1e-3 * np.exp(-((wl - X0) ** 2) / (2 * sigma**2))
    mw *= 1 + noise * np.random.default_rng(seed).standard_normal(points)
    return wl, 10 * np.log10(mw)


def test_raw_maximum() -> None:
    wl, p = gauss_dbm()
    r = peak_raw(wl, p)
    assert r.wavelength_nm == pytest.approx(X0, abs=0.001)  # within one point spacing (2 pm)
    assert r.power_dbm == pytest.approx(-30.0, abs=0.01)
    assert r.snr_db == pytest.approx(30.0, abs=0.5)


def test_gaussian_fit_noiseless_exact() -> None:
    wl, p = gauss_dbm()
    r = peak_gaussian(wl, p)
    assert r.wavelength_nm == pytest.approx(X0, abs=1e-6)
    assert r.fwhm_nm == pytest.approx(0.08, rel=1e-3)
    assert r.n_points >= 20
    assert "x0 = −b/(2c)" in r.log.formula


def test_gaussian_fit_unbiased_with_noise() -> None:
    results = [peak_gaussian(*gauss_dbm(noise=0.01, seed=s)) for s in range(100)]
    centres = np.array([r.wavelength_nm for r in results])
    errs = np.array([r.uncertainty_nm for r in results])
    assert abs(centres.mean() - X0) < 0.05e-3  # bias < 0.05 pm
    # reported uncertainty matches the observed scatter within a factor 2
    assert 0.5 < errs.mean() / centres.std() < 2.0


def test_centroid_of_symmetric_peak() -> None:
    wl, p = gauss_dbm()
    r = peak_centroid(wl, p)
    assert r.wavelength_nm == pytest.approx(X0, abs=0.5e-3)
    with pytest.raises(ValueError, match="level"):
        peak_centroid(wl, p, level=1.5)


def test_detection_limit_points_are_ignored() -> None:
    wl, p = gauss_dbm(points=1001, span=22.0, fwhm=0.3)
    p = p.copy()
    p[p < -55] = -120.0  # most points at the OSA limit, like the real FreqScan files
    p[-300:] = -59.0  # some real noise far from the peak
    ok = valid_mask(p)
    assert not ok[p == -120.0].any()
    r = peak_raw(wl, p)
    floor_dbm = 10 * np.log10(r.floor_mw)
    assert floor_dbm > -60  # floor from valid points, not -120 dBm
    assert r.snr_db < 35
    # without the limit the floor would be -120 dBm and the SNR far too high
    r_nolimit = peak_raw(wl, p, limit_dbm=None)
    assert r_nolimit.snr_db > 80
    assert noise_floor_mw([1.0, 2.0, 3.0]) == 2.0


def test_fallback_when_too_few_points() -> None:
    wl = np.linspace(1539.0, 1561.0, 1001)  # 22 pm spacing
    p = np.full(1001, -60.0)
    p[500] = -30.0  # line narrower than the point spacing: a single point
    r = find_peak(wl, p, "gaussian")
    assert r.fallback
    assert r.method == "raw"
    assert any("not possible" in w for w in r.log.warnings)


def test_find_peak_errors() -> None:
    wl, p = gauss_dbm()
    with pytest.raises(ValueError, match="Unknown"):
        find_peak(wl, p, "magic")
    with pytest.raises(ValueError, match="detection limit"):
        find_peak(wl, np.full_like(p, -120.0), "gaussian")


def test_log_to_dict_and_text() -> None:
    wl, p = gauss_dbm()
    log = find_peak(wl, p).log
    d = log.to_dict()
    assert d["params"]["detection_limit_dBm"] == -120.0
    assert any(s["name"] == "points in fit" for s in d["steps"])
    assert "Method: gaussian" in log.to_text()
