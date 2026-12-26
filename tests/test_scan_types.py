"""Kind of a parameter scan, automatic threshold and the tiles that belong to it."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from frsuite.analysis.series import fit_threshold
from frsuite.apps.analyze.series import scan_type, varied
from frsuite.core.model import MeasurementMode, Quantity, Source
from frsuite.io import MeasurementFile, open_measurement, write_measurement
from frsuite.io.saved_analysis import analysis_path, load_analysis
from test_tiles_and_plots import _open, _show, opened, window  # noqa: F401 - fixtures

from synthetic import scope_trace, spectrum
from test_analysis import _measurement


def _scan(tmp_path: Path, number: int, name: str, unit: str, values: list[float]) -> Path:
    group, key = name.split(".")
    m = _measurement(
        MeasurementMode.PARAMETER_SCAN,
        [spectrum(1550.0, points=801, peak_dbm=-30 + k, seed=k) for k in range(len(values))],
        [{group: {key: Quantity(v, unit, Source.READBACK)}} for v in values],
        plan={"kind": "parameter_scan", "columns": [name]},
        scope=[scope_trace() for _ in values],
    )
    for rec, v in zip(m.meta.sweeps, values, strict=True):
        rec.set(group, key, Quantity(v, unit, Source.READBACK))
    return write_measurement(m, tmp_path / f"{number:04d}_ParamScan_150000.npz")


def test_detected_kinds(tmp_path: Path, opened: dict[str, MeasurementFile]) -> None:  # noqa: F811
    assert scan_type(varied(opened["param"])) == "threshold"
    assert scan_type(varied(opened["harmonic"])) == "harmonic"
    assert scan_type(varied(opened["single"])) == "other"
    for n, (name, unit, values, kind) in enumerate(
        (
            ("generator.pulse_width", "ns", [10.0, 20.0, 50.0], "pulse"),
            ("osa.resolution", "nm", [0.03, 0.05, 0.1], "rbw"),
            ("generator.frequency", "Hz", [2000.0, 2001.0, 2002.0], "other"),
            ("osa.span", "nm", [1.0, 2.0, 5.0], "other"),
        )
    ):
        mf = open_measurement(_scan(tmp_path, 20 + n, name, unit, values))
        assert scan_type(varied(mf)) == kind


# ------------------------------------------------------------------ threshold
def test_threshold_is_found() -> None:
    rng = np.random.default_rng(1)
    x = np.linspace(0, 10, 21)
    y = 0.2 + 5 * np.maximum(0, x - 4.2) + rng.normal(0, 0.05, x.size)
    fit, (lo, hi), background = fit_threshold(x, y)
    assert background == pytest.approx(0.2, abs=0.05)
    assert (lo, hi) == (4.5, 10)
    assert fit.threshold == pytest.approx(4.2, abs=0.05)
    assert fit.slope == pytest.approx(5, rel=0.02)
    # order does not matter
    k = rng.permutation(x.size)
    assert fit_threshold(x[k], y[k])[0].threshold == pytest.approx(fit.threshold)
    # chosen points
    fit, (lo, hi), _bg = fit_threshold(x, y, (8.1, 5.9))
    assert (lo, hi, fit.n_points) == (6.0, 8.0, 5)


def test_threshold_without_background_uses_all_points() -> None:
    x = np.array([5.0, 6.0, 7.0, 8.0, 9.0])
    fit, (lo, _hi), background = fit_threshold(x, 2 * (x - 3))
    assert (lo, background) == (5, 0)
    assert fit.threshold == pytest.approx(3)


@pytest.mark.parametrize(
    ("x", "y"),
    [
        ([1, 2, 3], [0, 1, 2]),
        ([1, 1, 1, 1, 1], [1, 2, 3, 4, 5]),
        ([1, 2, 3, 4, 5], [5, 4, 3, 2, 1]),
        ([1, 2, 3, 4, 5], [np.nan] * 5),
    ],
)
def test_no_threshold(x: list[float], y: list[float]) -> None:
    with pytest.raises(ValueError, match=r"needed|rise|fewer"):
        fit_threshold(x, y)


# ------------------------------------------------------------------ view
def _front(page, key: str) -> bool:  # type: ignore[no-untyped-def]
    return page.panels.in_front(key)


@pytest.mark.gui
def test_kind_sets_tiles_and_is_stored(qtbot, window, opened, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]  # noqa: F811
    pulse = _scan(tmp_path, 21, "generator.pulse_width", "ns", [10.0, 20.0, 50.0])
    messages: list[str] = []
    window.analysis.message.connect(lambda _level, text: messages.append(text))
    _open(window, opened)
    window.analysis.open_paths([pulse])
    window.resize(1500, 950)
    window.show()
    page = _show(window, "ParamScan")
    qtbot.wait(100)
    said = [m for m in messages if "detected" in m]
    assert len(said) == 1  # once for all files
    assert "1 × Pulse length comparison" in said[0]
    window.analysis.refresh_current()
    assert len([m for m in messages if "detected" in m]) == 1

    def show(name: str) -> None:
        page.file.setCurrentIndex(next(i for i, m in enumerate(page._files) if name in m.name))
        qtbot.wait(50)

    show("0021")
    assert page.type.currentText() == "Pulse length comparison (detected)"
    assert all(_front(page, k) for k in ("over", "width", "trace"))
    assert page.all_pulses.isChecked()
    names = [label.text for _s, label in page.p_trace.getPlotItem().legend.items]
    assert names[:3] == ["10 ns", "20 ns", "50 ns"]
    pulses = len(page.p_trace.getPlotItem().listDataItems())
    page.select_sweep(0)  # the pulses of all sweeps stay
    assert len(page.p_trace.getPlotItem().listDataItems()) == pulses

    show("0003")
    assert _front(page, "spec")
    assert _front(page, "table")
    assert page.linear.isChecked()
    assert page.total.isChecked()
    assert not page.all_pulses.isChecked()
    assert 2.5 < page._fit.threshold < 4.5
    assert "Threshold" in page.fit_text.text()
    # other points: stored, and back to automatic
    path = page.shown.mf.path
    page._set_fit_range((6.5, 10.5))
    assert page._fit.n_points == 4
    assert load_analysis(path).param_scan["fit_range"] == [6.5, 10.5]
    assert page.table()[1]["threshold fit: points"] == 4
    show("0021")
    show("0003")
    assert page._fit.n_points == 4
    page.linear.setChecked(False)  # the fit is the same in dBm
    assert page._fit.n_points == 4
    page.fit_auto.click()
    assert page._fit_range is None

    page.type.setCurrentIndex(page.type.findData("pulse"))
    assert load_analysis(path).param_scan == {"type": "pulse"}
    assert not page.fit.isChecked()
    assert "Pulse length comparison" in page.header.text()
    page.set_kind(page.shown.mf, "threshold")  # the detected kind needs no entry
    assert load_analysis(path).param_scan is None
    # a chosen kind counts in the overview, also of a measurement not shown
    other = next(m for m in page._files if "0004" in m.name)
    page.set_kind(other, "rbw")
    assert "OSA resolution" in [r.text for r in page._rows if not r.cells]
    assert page.shown.mf.path == path
    show("0005")
    assert not page.type.isEnabled()
    assert not analysis_path(page.shown.mf.path).exists()
