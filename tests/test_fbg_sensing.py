"""FBG finder, temperature / strain and manual RBW / points."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from frsuite.analysis.fbg_finder import (
    FbgLine,
    FinderSettings,
    Grating,
    find_gratings,
    find_lines,
    locate_gratings,
)
from frsuite.analysis.resonator import C0, ResonatorSettings
from frsuite.analysis.sensing import (
    Calibration,
    assign_calibrations,
    fit_calibration,
    typical_sensitivity_pm,
)
from frsuite.apps.analyze.compute import AnalysisParams, evaluate, find_fbgs, grating_rows
from frsuite.apps.analyze.sensor import load_calibrations, save_calibrations, sensor_series
from frsuite.io import open_measurement

from synthetic import spectrum
from test_analysis import F0, make_files


def _lines(
    centres: dict[float, float], floor: float = -75.0, dips: bool = False, seed: int = 1
) -> tuple[np.ndarray, np.ndarray]:
    """Several 80-pm lines (centre → level or depth in dB) with noise on 1539-1561 nm."""
    x = np.linspace(1539, 1561, 4401)
    y = np.full_like(x, 10 ** (floor / 10))
    for c, v in centres.items():
        g = np.exp(-4 * np.log(2) * ((x - c) / 0.08) ** 2)
        if dips:
            y *= 1 - (1 - 10 ** (-v / 10)) * g
        else:
            y += 10 ** (v / 10) * g
    y *= 1 + 0.03 * np.random.default_rng(seed).standard_normal(x.size)
    return x, 10 * np.log10(y)


def test_finds_all_peaks_with_values() -> None:
    truth = {1540.3: -45.0, 1545.2: -55.0, 1546.0: -50.0, 1560.0: -47.0}
    x, p = _lines(truth)
    found = find_lines(x, p, rbw_nm=0.03)
    assert [ln.wavelength_nm for ln in found] == pytest.approx(list(truth), abs=0.002)
    assert [ln.level_dbm for ln in found] == pytest.approx(list(truth.values()), abs=0.5)
    assert all(ln.width_nm == pytest.approx(0.08, rel=0.1) for ln in found)


def test_finds_dips_on_a_slope() -> None:
    x, p = _lines({1545.0: 15.0, 1555.0: 20.0}, floor=-40, dips=True)
    p += (x - 1550) * 0.5  # source not flat
    st = FinderSettings(kind="dips")
    found = find_lines(x, p, st)
    assert [ln.wavelength_nm for ln in found] == pytest.approx([1545.0, 1555.0], abs=0.003)
    assert found[0].width_nm == pytest.approx(0.08, rel=0.15)
    assert find_lines(x, p, FinderSettings()) == []


def test_noise_spikes_and_ase_are_no_gratings() -> None:
    rng = np.random.default_rng(3)
    x = np.linspace(1539, 1561, 1001)
    p = np.full(x.size, -120.0)  # most points at the detection limit
    hits = rng.choice(x.size, 120, replace=False)
    p[hits] = rng.uniform(-90, -72, 120)
    assert find_lines(x, p) == []
    ase = -70 + 30 * np.exp(-(((x - 1550) / 4) ** 2))
    assert find_lines(x, ase) == []
    assert find_lines(x, np.full(x.size, -120.0)) == []
    assert find_lines(x[:3], p[:3]) == []
    with pytest.raises(ValueError, match="unknown kind"):
        find_lines(x, p, FinderSettings(kind="x"))


def test_drifting_grating_stays_one_grating() -> None:
    sweeps = [_lines({1545.0 + 0.2 * k: -45.0, 1555.0: -50.0}, seed=k) for k in range(10)]
    sweeps_with_gap = [*sweeps[:4], None, *sweeps[4:]]
    found = find_gratings(sweeps_with_gap)
    assert len(found) == 2
    lo, hi = found[0].span_nm
    assert (lo, hi) == pytest.approx((1545.0, 1546.8), abs=0.005)
    w = found[0].wavelengths(11)
    assert np.isnan(w[4])
    assert np.isfinite(w).sum() == 10


def test_position_from_a_frequency_scan() -> None:
    res = ResonatorSettings(dispersion_ps_nm_km=0.0)
    lengths = {1545.0: 1000.0, 1555.0: 1002.0}
    f0 = {w: C0 / (res.k * res.group_index * length) for w, length in lengths.items()}
    freqs = np.linspace(min(f0.values()) * 0.998, max(f0.values()) * 1.002, 121)
    sweeps = []
    for k, f in enumerate(freqs):
        level = {w: -45 - 30 * ((f / f0[w] - 1) / 5e-4) ** 2 for w in f0}
        sweeps.append(_lines({w: v for w, v in level.items() if v > -80}, seed=k))
    found = find_gratings(sweeps)
    assert locate_gratings(found, [2 * f for f in freqs], res, divider=2)
    assert [g.length_m for g in found] == pytest.approx([1000.0, 1002.0], abs=0.1)
    assert found[1].offset_m == pytest.approx(2.0, abs=0.1)
    assert found[0].note == ""
    # not a scan: nothing is claimed
    assert not locate_gratings(found, [1000.0] * len(freqs), res)


def test_close_gratings_are_marked_as_not_resolved() -> None:
    res = ResonatorSettings()
    waves = {1540.0: 24800.0, 1560.0: 24800.5, 1550.0: 24830.0}
    freqs = np.arange(4100.0, 4125.0, 0.01)
    gratings = []
    for w, length in sorted(waves.items()):
        delay = res.dispersion_ps_nm_km * res.k * length / 1000 * (w - 1550.0) * 1e-12
        f_res = 1 / (res.k * res.group_index * length / C0 + delay)
        level = -45 - 3 * ((freqs - f_res) / 0.1) ** 2
        gratings.append(
            Grating([FbgLine(k, w, float(v), 30.0, 0.05) for k, v in enumerate(level) if v > -60])
        )
    assert locate_gratings(gratings, list(freqs), res)
    assert [g.offset_m for g in gratings] == pytest.approx([0.0, 30.0, 0.5], abs=0.05)
    # window ± 0.1 Hz = 0.6 m, and 1 ps/(nm km) over 20 nm = 0.10 m
    assert gratings[0].length_range_m == pytest.approx(0.60, abs=0.04)
    assert gratings[2].length_range_m == pytest.approx(0.70, abs=0.04)
    assert "FBG 3 not resolved" in gratings[0].note
    assert "FBG 1 not resolved" in gratings[2].note
    assert gratings[1].note == ""


def test_fbgs_of_files(tmp_path: Path) -> None:
    files = make_files(tmp_path)
    scan = open_measurement(files["scan"])
    sel = [(scan, i) for i in range(scan.n_sweeps)]
    params = AnalysisParams()
    found = find_fbgs(sel, params)
    assert [round(g.best.wavelength_nm) for g in found] == [1545, 1555]
    rows = grating_rows(sel, found)
    assert rows[0]["L [m]"] == pytest.approx(C0 / (2 * 1.468 * F0), rel=0.01)
    hop = open_measurement(files["hop"])
    rows = grating_rows([(hop, 0)], find_fbgs([(hop, 0)], params))
    assert "L [m]" not in rows[0]


# --------------------------------------------------------------------------- sensing
def test_calibration_forwards_and_backwards() -> None:
    for k2 in (0.0, 0.01, -0.005):
        c = Calibration(1550.0, k1_pm=10.0, k2_pm=k2, lambda0_nm=1550.0, value0=20.0)
        temps = np.array([-20.0, 20.0, 80.0, 200.0])
        waves = [c.wavelength(t) for t in temps]
        assert c.values(waves) == pytest.approx(temps)
    with pytest.raises(ValueError, match="reference"):
        Calibration(1550.0).values([1550.0])
    assert typical_sensitivity_pm(1550, "temperature") == pytest.approx(10.34, abs=0.01)
    assert typical_sensitivity_pm(1550, "strain") == pytest.approx(1.209, abs=0.001)


def test_calibration_fit() -> None:
    t = np.array([20.0, 30, 40, 50, 60, 70])
    noise = np.array([0.1, -0.1, 0.05, -0.05, 0.1, -0.1]) * 1e-3
    c = fit_calibration(list(t), list(1550 + (t - 20) * 9.8e-3 + noise))
    assert c.k1_pm == pytest.approx(9.8, abs=0.02)
    assert c.k1_err_pm is not None
    assert c.k1_err_pm < 0.01
    assert c.values([1550.0 + 0.098])[0] == pytest.approx(30.0, abs=0.05)
    p = fit_calibration(list(t), list(1550 + (t - 20) * 9e-3 + (t - 20) ** 2 * 1e-5), order=2)
    assert (p.k1_pm, p.k2_pm) == pytest.approx((9.0, 0.01), rel=1e-3)
    with pytest.raises(ValueError, match="at least 2"):
        fit_calibration([20.0, 20.0], [1550.0, 1550.1])


def test_calibrations_are_stored_and_assigned_once(tmp_path: Path) -> None:
    a, b = Calibration(1550.0, k1_pm=9.0), Calibration(1551.0, "strain", 1.2)
    path = tmp_path / "calibrations.json"
    save_calibrations(path, [a, b])
    assert load_calibrations(path) == [a, b]
    path.write_text('[{"centre_nm": 1}, {"quantity": "x"}, 5]', encoding="utf-8")
    assert [c.centre_nm for c in load_calibrations(path)] == [1.0]
    path.write_text("{broken", encoding="utf-8")
    assert load_calibrations(path) == []
    assert assign_calibrations([a, b], [1550.2, 1550.9, 1560.0]) == [a, b, None]
    assert assign_calibrations([a], [1550.4, 1549.9]) == [None, a]


def test_sensor_series() -> None:
    sweeps = [_lines({1545.0 + 0.0103 * k: -45.0, 1555.0: -50.0}, seed=k) for k in range(5)]
    found = find_gratings(sweeps)
    own = Calibration(1545.0, k1_pm=10.3, lambda0_nm=1545.0, value0=25.0)
    one, two = sensor_series(found, 5, [own])
    assert one.stored
    assert one.value == pytest.approx([25, 26, 27, 28, 29], abs=0.15)
    assert not two.stored
    assert two.value == pytest.approx(np.zeros(5), abs=0.15)


# --------------------------------------------------------------------------- RBW and points
def test_manual_rbw_and_points(tmp_path: Path) -> None:
    mf = open_measurement(make_files(tmp_path)["hop"])  # 801 points, 2 nm, RBW 0.03 nm
    auto = evaluate(mf, 0, AnalysisParams()).spectrum
    assert auto is not None
    assert auto.oversampling_factor == pytest.approx(2 / 800 / 0.03)
    rbw = evaluate(mf, 0, AnalysisParams(rbw_manual_nm=0.06)).spectrum
    assert rbw is not None
    assert rbw.rbw_nm == 0.06
    assert rbw.p_total_mw == pytest.approx(auto.p_total_mw / 2)
    pts = evaluate(mf, 0, AnalysisParams(points_manual=401)).spectrum
    assert pts is not None
    assert pts.step_nm == pytest.approx(2 / 400)
    assert pts.p_total_mw == pytest.approx(auto.p_total_mw * 2)
    assert any("401 points set by hand" in w for w in pts.log.warnings)
    same = evaluate(mf, 0, AnalysisParams(points_manual=801)).spectrum
    assert same is not None
    assert same.p_total_mw == pytest.approx(auto.p_total_mw)
    assert not any("set by hand" in w for w in same.log.warnings)


def test_manual_values_survive_saving() -> None:
    p = AnalysisParams(rbw_manual_nm=0.05, points_manual=2001, fbg_kind="dips")
    q = AnalysisParams.from_dict(p.to_dict())
    assert q == p
    assert q.as_parameters()["RBW"] == "0.05 nm (manual)"
    bad = AnalysisParams.from_dict({"rbw_manual_nm": -1, "points_manual": 0})
    assert (bad.rbw_manual_nm, bad.points_manual) == (None, None)


def test_spectrum_helper_is_found() -> None:
    sp = spectrum(1550.0)
    assert len(find_lines(sp[:, 0], sp[:, 1])) == 1
